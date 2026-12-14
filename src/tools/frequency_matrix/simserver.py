"""fmsim: the chip simulator as a process. fmtool (and fmtrain --verify) talk to it over TCP.

    fmsim --profile a7 --port 5555            # then, in another terminal:
    fmtool --target sim://127.0.0.1:5555 load src/tools/frequency_matrix/examples/sum_inverse.json

Two engines behind the same protocol:
  --engine model  the bit-exact Python model (instant; default)
  --engine rtl    the VHDL (fm_chip) running in GHDL - the simulation used for the RTL tests. It cannot run
                  in real time, so simulated time advances in windows: every stimulus change is followed by
                  --window-ms of simulated time (default 1.1 ms: two default gate times) in which the RTL
                  measures its inputs and runs its passes; "pass" advances one more window.

Protocol: one JSON object per line, one reply line per request.
  {"op": "spi", "mosi": "<hex>"}              -> {"miso": "<hex>"}     one SPI frame (CS_N low throughout)
  {"op": "update"} / {"op": "sync"} / {"op": "reset"}                 pin pulses
  {"op": "irq"}                               -> {"irq": false}
  {"op": "stim", "pin": 0, "hz": 1000.0, "level": 1}                  stimulus (hz and level optional)
  {"op": "import", "slot": 0, "value": 123}                           write a value-link import slot
  {"op": "outputs"}                           -> {"outputs": [...]}   what every output pin drives
  {"op": "inputs"}                            -> {"inputs": [...]}    stimulus and measured values
  {"op": "pass", "n": 1}                                              force passes (free-running loops)
  {"op": "info"}                              -> profile, pass count, last pass length in clocks
  {"op": "shutdown"}                          stops the server (only with --allow-shutdown)
Errors come back as {"error": "..."}. Several clients may connect; they share one chip.
"""
import argparse
import json
import socketserver
import sys
import threading
from .chipmodel import ChipModel
from .profile import PROFILES


class _State:
    def __init__(self, model, allow_shutdown, verbose):
        self.model = model
        self.lock = threading.Lock()
        self.allow_shutdown = allow_shutdown
        self.verbose = verbose
        self.server = None


def handle(st, req):
    m = st.model
    op = req.get('op')
    if op == 'spi':
        return {'miso': m.spi(bytes.fromhex(req['mosi'])).hex()}
    if op == 'update':
        m.update_pin(); return {}
    if op == 'sync':
        m.sync_pin(); return {}
    if op == 'reset':
        m.reset(); return {}
    if op == 'irq':
        return {'irq': m.irq}
    if op == 'stim':
        m.set_input(int(req['pin']), req.get('hz'), req.get('level')); return {}
    if op == 'import':
        m.set_import(int(req['slot']), int(req['value'])); return {}
    if op == 'outputs':
        r = {'outputs': m.outputs()}
        if hasattr(m, 'warnings') and m.warnings():
            r['warnings'] = m.warnings()
        return r
    if op == 'inputs':
        return {'inputs': [{'pin': i, 'hz': m.in_hz[i], 'level': m.in_lvl[i], 'step': m.in_val[i]}
                           for i in range(m.p.n_in)]}
    if op == 'pass':
        for _ in range(int(req.get('n', 1))):
            m.run_pass()
        return {'passes': m.passes}
    if op == 'info':
        r = {'profile': m.p.as_dict(), 'engine': 'rtl' if m.measure_mode == 'rtl' else 'model',
             'passes': m.passes, 'pass_clocks': m.pass_clocks, 'measure': m.measure_mode, 'sync_count': m.sync_count}
        if hasattr(m, 'sim_time_ns'):
            r['sim_time_ns'] = m.sim_time_ns()
        return r
    if op == 'shutdown':
        if not st.allow_shutdown:
            raise ValueError('shutdown not allowed (start fmsim with --allow-shutdown)')
        threading.Thread(target=st.server.shutdown, daemon=True).start()
        return {}
    raise ValueError(f'unknown op {op!r}')


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        st = self.server.state
        if st.verbose:
            print(f'client {self.client_address[0]}:{self.client_address[1]} connected', flush=True)
        for line in self.rfile:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                with st.lock:
                    resp = handle(st, req)
                if st.verbose and req.get('op') != 'spi':
                    print('>', line.decode()[:200], flush=True)
            except Exception as e:        # report the error to the client, keep serving
                resp = {'error': f'{type(e).__name__}: {e}'}
            self.wfile.write((json.dumps(resp) + '\n').encode())
            self.wfile.flush()


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_engine(engine, profile, measure='gate', window_ms=None, hdl=None):
    if engine == 'rtl':
        from .rtl import RtlChip
        return RtlChip(profile, None if window_ms is None else window_ms / 1000, hdl=hdl)
    return ChipModel(profile, measure)


def serve(profile='a7', host='127.0.0.1', port=5555, measure='gate', allow_shutdown=False, verbose=False,
          ready=None, engine='model', window_ms=None, hdl=None):
    st = _State(make_engine(engine, profile, measure, window_ms, hdl), allow_shutdown, verbose)
    srv = _Server((host, port), _Handler)
    srv.state = st
    st.server = srv
    if ready:
        ready(srv.server_address)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        if hasattr(st.model, 'close'):
            st.model.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog='fmsim', description='Frequency matrix chip simulator (TCP server for fmtool).')
    ap.add_argument('--profile', default='a7', choices=sorted(PROFILES), help='chip build to simulate (default a7)')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=5555)
    ap.add_argument('--measure', default='gate', choices=['gate', 'ideal'],
                    help='input measurement: as the RTL after one gate (default), or exact floor(f * 2^48 / f_core)')
    ap.add_argument('--engine', default='model', choices=['model', 'rtl'],
                    help='model: bit-exact Python model (default); rtl: the VHDL in GHDL, in timed windows')
    ap.add_argument('--window-ms', type=float, help='rtl engine: simulated time after each stimulus (default 1.1)')
    ap.add_argument('--hdl-dir', help='rtl engine: src/matrix directory (default: from this repository)')
    ap.add_argument('--allow-shutdown', action='store_true', help='let a client stop the server')
    ap.add_argument('-v', '--verbose', action='store_true')
    a = ap.parse_args(argv)
    p = PROFILES[a.profile]

    def ready(addr):
        print(f'fmsim: {a.engine} engine, profile {p.name} ({p.n_in} in / {p.n_out} out / {p.m} FAs, '
              f'core {p.f_core / 1e6:g} MHz), listening on {addr[0]}:{addr[1]}', flush=True)
    if a.engine == 'rtl':
        print('fmsim: building and starting the RTL simulation (GHDL) ...', flush=True)
    try:
        serve(a.profile, a.host, a.port, a.measure, a.allow_shutdown, a.verbose, ready, a.engine, a.window_ms,
              a.hdl_dir)
    except KeyboardInterrupt:
        print('fmsim: stopped')
    except OSError as e:
        sys.exit(f'fmsim: {e}')


if __name__ == '__main__':
    main()
