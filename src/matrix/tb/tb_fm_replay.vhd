-- Replay testbench: runs a script written by the host tool (frequency_matrix, RecordTransport)
-- through the RTL, so the host tool and the Python simulator can be checked against fm_chip.
--
-- Script lines (IN_FILE):
--   S <hex>         one SPI frame (CS_N low throughout), MSB first; writes "S <miso hex>" to OUT_FILE
--   U | Y | R       pulse UPDATE / SYNC / RST_N
--   W <clocks>      wait
--   F <pin> <per>   square wave with a period of <per> core clocks on input <pin> (0 = stop, hold level)
--   L <pin> <0|1>   level of input <pin> (while no square wave runs)
--   C <out> <clk>   count rising edges of output <out> over <clk> clocks; writes "C <count>"
--   O               writes "O <out_oe bits> <out_pins bits> <irq>" (output pin 0 rightmost)
--   T               writes "T <simulation time in ns>"
--   Q               end of simulation
-- Every line gets exactly one reply line (other commands reply "K"), and the output is flushed after each
-- reply, so IN_FILE / OUT_FILE can be named pipes: then the simulation runs interactively under fmsim
-- (--engine rtl), and simulated time only advances while commands run (timed windows, not real time).
-- Generics default to the Artix-7 / ECP5 prototype build (profile a7: 8 in, 4 out, 32 FAs, 20 MHz).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.fm_pkg.all;

entity tb_fm_replay is
  generic (
    IN_FILE  : string := "replay_in.txt";
    OUT_FILE : string := "replay_out.txt";
    N_IN : positive := 8; N_OUT : positive := 4; M : positive := 32; B : positive := 2;
    N_IMP : positive := 4; N_EXP : positive := 4; N_ROUTE : positive := 16; N_LEV : positive := 16;
    N_TX : natural := 1; N_RX : natural := 1; FULL_SCALE_DIV : positive := 10;
    TCLK_PS : positive := 50000;            -- 20 MHz core clock
    SPI_HALF_CLOCKS : positive := 8          -- SCLK = f_core / 16, the RTL's limit
  );
end entity;

architecture sim of tb_fm_replay is
  constant TCLK : time := TCLK_PS * 1 ps;
  constant TH   : time := SPI_HALF_CLOCKS * TCLK;
  signal clk : std_logic := '0';
  signal rst_n : std_logic := '0';
  signal in_pins : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal out_pins, out_oe : std_logic_vector(N_OUT-1 downto 0);
  signal sclk : std_logic := '0';                 -- SPI mode 0: SCLK idles low
  signal cs_n : std_logic := '1';
  signal io_in : std_logic_vector(3 downto 0) := (others => '0');
  signal io_out, io_oe : std_logic_vector(3 downto 0);
  signal update_pin, sync_pin : std_logic := '0';
  signal irq : std_logic;
  type int_array is array (0 to N_IN-1) of natural;
  signal per : int_array := (others => 0);
  signal lvl : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal done : boolean := false;
begin
  clk <= not clk after TCLK / 2 when not done;

  dut : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => B, N_IMP => N_IMP, N_EXP => N_EXP,
                 N_ROUTE => N_ROUTE, N_LEV => N_LEV, N_TX => N_TX, N_RX => N_RX,
                 FULL_SCALE_DIV => FULL_SCALE_DIV)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => rst_n, in_pins => in_pins,
              out_pins => out_pins, out_oe => out_oe, spi_sclk => sclk, spi_cs_n => cs_n,
              spi_io_in => io_in, spi_io_out => io_out, spi_io_oe => io_oe,
              update_pin => update_pin, sync_pin => sync_pin, boot_pin => '0', irq => irq);

  -- input generators: edges placed between clock edges (10 ns after a multiple of the half clock grid)
  g_pin : for i in 0 to N_IN-1 generate
    process
      variable t_ns, d_ns : integer;
      variable half : time;
    begin
      if done then wait; end if;
      if per(i) = 0 then
        in_pins(i) <= lvl(i);
        wait on per, lvl, done;
      else
        t_ns := now / 1 ns;
        d_ns := (10 - t_ns mod 50 + 50) mod 50;              -- align to 10 ns past a 50 ns grid point
        wait for d_ns * 1 ns;
        half := per(i) * TCLK / 2;
        while per(i) /= 0 and not done loop
          in_pins(i) <= '1';
          wait on per, done for half;
          exit when per(i) = 0 or per'event or done;
          in_pins(i) <= '0';
          wait on per, done for half;
          exit when per'event or done;
        end loop;
      end if;
    end process;
  end generate;

  p_main : process
    file fin  : text;
    file fout : text;
    variable l, o : line;
    variable c : character;
    variable s : string(1 to 8192);
    variable n, pin, val, cnt : integer;
    variable prev : std_logic;
    variable good : boolean;
    variable byte_in, byte_out : std_logic_vector(7 downto 0);
    constant HEX : string(1 to 16) := "0123456789abcdef";

    function hexval(ch : character) return natural is
    begin
      case ch is
        when '0' to '9' => return character'pos(ch) - character'pos('0');
        when 'a' to 'f' => return character'pos(ch) - character'pos('a') + 10;
        when 'A' to 'F' => return character'pos(ch) - character'pos('A') + 10;
        when others => return 0;
      end case;
    end function;

    procedure ack is
      variable a : line;
    begin
      write(a, 'K'); writeline(fout, a); flush(fout);
    end procedure;

    procedure wait_clocks(k : natural) is
    begin
      for j in 1 to k loop wait until rising_edge(clk); end loop;
    end procedure;
  begin
    file_open(fin, IN_FILE, read_mode);       -- input first: with named pipes the writer opens first too
    file_open(fout, OUT_FILE, write_mode);
    rst_n <= '0'; wait_clocks(10); rst_n <= '1';
    wait_clocks(N_IMP + M + 20);                              -- value RAM clear after reset
    while not endfile(fin) loop
      readline(fin, l);
      if l'length = 0 then ack; next; end if;
      read(l, c);
      case c is
        when 'S' =>
          read(l, c);                                         -- the space
          n := l'length;
          s(1 to n) := l.all;
          cs_n <= '0'; wait for TH;
          write(o, string'("S "));
          for bi in 0 to n / 2 - 1 loop
            byte_in := std_logic_vector(to_unsigned(hexval(s(2 * bi + 1)) * 16 + hexval(s(2 * bi + 2)), 8));
            for k in 7 downto 0 loop
              io_in(0) <= byte_in(k);
              wait for TH;
              sclk <= '1';
              if io_oe(1) = '1' then byte_out(k) := io_out(1); else byte_out(k) := '0'; end if;
              wait for TH;
              sclk <= '0';
            end loop;
            write(o, HEX(to_integer(unsigned(byte_out(7 downto 4))) + 1));
            write(o, HEX(to_integer(unsigned(byte_out(3 downto 0))) + 1));
          end loop;
          wait for TH; cs_n <= '1'; wait for 4 * TH;
          writeline(fout, o); flush(fout);
        when 'U' =>
          update_pin <= '1'; wait_clocks(4); update_pin <= '0'; wait_clocks(8); ack;
        when 'Y' =>
          sync_pin <= '1'; wait_clocks(4); sync_pin <= '0'; wait_clocks(8); ack;
        when 'R' =>
          rst_n <= '0'; wait_clocks(10); rst_n <= '1'; wait_clocks(N_IMP + M + 20); ack;
        when 'W' =>
          read(l, n); wait_clocks(n); ack;
        when 'F' =>
          read(l, pin); read(l, n);
          per(pin) <= n; wait for 0 ns; wait_clocks(1); ack;
        when 'L' =>
          read(l, pin); read(l, val);
          if val = 1 then lvl(pin) <= '1'; else lvl(pin) <= '0'; end if;
          wait_clocks(4); ack;
        when 'C' =>
          read(l, pin); read(l, n);
          cnt := 0;
          prev := out_pins(pin);
          for j in 1 to n loop
            wait until rising_edge(clk);
            if out_pins(pin) = '1' and prev = '0' then cnt := cnt + 1; end if;
            prev := out_pins(pin);
          end loop;
          write(o, string'("C "));
          write(o, cnt);
          writeline(fout, o); flush(fout);
        when 'O' =>
          write(o, string'("O "));
          for j in N_OUT-1 downto 0 loop write(o, std_logic'image(out_oe(j))(2)); end loop;
          write(o, ' ');
          for j in N_OUT-1 downto 0 loop write(o, std_logic'image(out_pins(j))(2)); end loop;
          write(o, ' ');
          write(o, std_logic'image(irq)(2));
          writeline(fout, o); flush(fout);
        when 'T' =>
          write(o, string'("T "));
          write(o, now / 1 ns);
          writeline(fout, o); flush(fout);
        when 'Q' =>
          ack; exit;
        when others => ack;
      end case;
    end loop;
    done <= true;
    report "replay done" severity note;
    wait;
  end process;
end architecture;
