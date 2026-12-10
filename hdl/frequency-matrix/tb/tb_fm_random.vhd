-- Testbench: random cross-check against the reference model (tb/gen_random.py).
--
-- For each case in tb/random_cases.txt: set the input pin levels, write C1-C8, the
-- FA lists, the schedule and the level ends into the shadow bank over SPI, clear the
-- status, commit, wait until the pass is finished, then read back all M FA values and
-- the loop flag and compare them with the model. Generic B_ENG sets the number of
-- engines, so the same cases can be run with 1, 2, 3 ... engines.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.fm_pkg.all;
use work.fm_tb_pkg.all;

entity tb_fm_random is
  generic (B_ENG : positive := 2; CASES_FILE : string := "tb/random_cases.txt";
           G_N_IN : positive := 64; G_N_OUT : positive := 16; G_M : positive := 64; G_N_IMP : positive := 16;
           G_N_TX : natural := 5; G_N_RX : natural := 8);   -- must match gen_random.py
end entity;

architecture sim of tb_fm_random is
  constant N_IN  : natural := G_N_IN;
  constant N_OUT : natural := G_N_OUT;
  constant M     : natural := G_M;
  constant N_IMP : natural := G_N_IMP;
  constant FA_B  : natural := IN_BASE + N_IN + N_IMP;     -- 96

  signal clk      : std_logic := '0';
  signal rst_n    : std_logic := '0';
  signal in_pins  : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal out_pins, out_oe : std_logic_vector(N_OUT-1 downto 0);
  signal sclk, cs_n, mosi : std_logic := '0';
  signal miso     : std_logic;
  signal io_in, io_out, io_oe : std_logic_vector(3 downto 0);
  signal irq      : std_logic;
  signal done     : boolean := false;
begin
  clk <= not clk after TCLK / 2 when not done;
  io_in <= "000" & mosi;
  miso <= io_out(1) when io_oe(1) = '1' else '0';

  dut : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => B_ENG, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 64, N_TX => G_N_TX, N_RX => G_N_RX)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => rst_n, in_pins => in_pins,
              out_pins => out_pins, out_oe => out_oe, spi_sclk => sclk, spi_cs_n => cs_n,
              spi_io_in => io_in, spi_io_out => io_out, spi_io_oe => io_oe,
              update_pin => '0', sync_pin => '0', boot_pin => '0', irq => irq);

  main : process
    file f : text;
    variable ln : line;
    variable ncases, nfa, nlev, pins, loop_exp, asrc, n, x, hi, lo : integer;
    variable nerr, nchecked, ncase_err : natural := 0;
    variable ws : word_array(0 to 63);
    variable rd_lo, rd_hi : word_array(0 to M-1);
    variable got, expv : val_t;
    variable w : word_t;

    procedure wr(addr : natural; wd : word_t) is begin spi_write1(sclk, cs_n, mosi, miso, addr, wd); end procedure;
    procedure cmd(c : std_logic_vector(7 downto 0)) is begin spi_cmd(sclk, cs_n, mosi, miso, c); end procedure;
    procedure rreg(addr : natural; wd : out word_t) is
      variable r1 : word_array(0 to 0);
    begin
      spi_read(sclk, cs_n, mosi, miso, addr, r1); wd := r1(0);
    end procedure;
    procedure wait_idle is
      variable s : word_t;
    begin
      loop
        wait for 2 us; rreg(R_STATUS, s);
        exit when s(5) = '0' and s(2) = '0';       -- no commit pending, no pass running
      end loop;
      wait for 20 us;                               -- longer than any pass here; then confirm
      loop
        rreg(R_STATUS, s);
        exit when s(5) = '0' and s(2) = '0';
        wait for 2 us;
      end loop;
    end procedure;
  begin
    cs_n <= '1';
    wait for 100 ns; rst_n <= '1'; wait for 200 ns;
    -- class-0 gate never ends and no timeout: inputs report value 0, only their level is used
    for b in 0 to 1 loop
      wr(R_GATE, x"FFFFFFFF"); wr(R_TIMEOUT, w32(0));
      cmd(x"10"); wait_idle;
    end loop;

    file_open(f, CASES_FILE, read_mode);
    readline(f, ln); read(ln, ncases);
    for c in 1 to ncases loop
      readline(f, ln); read(ln, nfa); read(ln, nlev); read(ln, pins); read(ln, loop_exp);
      in_pins(7 downto 0) <= std_logic_vector(to_unsigned(pins, 8));
      -- C1..C8
      readline(f, ln);
      for i in 1 to 8 loop
        read(ln, hi); read(ln, lo);
        write_c(sclk, cs_n, mosi, miso, i, to_unsigned(hi, 24) & to_unsigned(lo, 24));
      end loop;
      -- lists: header (length, ADD/SUB source) + entries, one burst per FA
      for i in 0 to nfa - 1 loop
        readline(f, ln); read(ln, asrc); read(ln, n);
        ws(0) := hdr(n, asrc);
        for k in 1 to n loop read(ln, x); ws(k) := w32(x); end loop;
        spi_write(sclk, cs_n, mosi, miso, R_LIST + i * LIST_LEN, ws(0 to n));
      end loop;
      -- schedule and level ends
      readline(f, ln);
      for i in 0 to nfa - 1 loop read(ln, x); ws(i) := w32(x); end loop;
      spi_write(sclk, cs_n, mosi, miso, R_SCHED, ws(0 to nfa - 1));
      readline(f, ln);
      for i in 0 to nlev - 1 loop read(ln, x); ws(i) := w32(x); end loop;
      spi_write(sclk, cs_n, mosi, miso, R_LEVEND, ws(0 to nlev - 1));
      wr(R_NLEV, w32(nlev));
      -- clear status, commit, wait for the pass
      cmd(x"30");
      cmd(x"10");
      wait_idle;
      -- read back all FA values (burst) and compare
      spi_read(sclk, cs_n, mosi, miso, R_VLO + FA_B, rd_lo);
      spi_read(sclk, cs_n, mosi, miso, R_VHI + FA_B, rd_hi);
      readline(f, ln);
      ncase_err := 0;
      for i in 0 to M - 1 loop
        read(ln, hi); read(ln, lo);
        expv := to_unsigned(hi, 24) & to_unsigned(lo, 24);
        got := unsigned(rd_hi(i)(15 downto 0)) & unsigned(rd_lo(i));
        nchecked := nchecked + 1;
        if got /= expv then
          ncase_err := ncase_err + 1;
          if ncase_err <= 3 then
            report "case " & integer'image(c) & " FA" & integer'image(i) & ": got 0x" & to_hstring(got)
                   & " expected 0x" & to_hstring(expv) severity error;
          end if;
        end if;
      end loop;
      rreg(R_STATUS, w);
      if (w(1) = '1') /= (loop_exp = 1) then
        ncase_err := ncase_err + 1;
        report "case " & integer'image(c) & ": loop flag " & std_logic'image(w(1))
               & ", expected " & integer'image(loop_exp) severity error;
      end if;
      nerr := nerr + ncase_err;
      if c mod 25 = 0 then
        report "case " & integer'image(c) & " of " & integer'image(ncases) & ", mismatches so far "
               & integer'image(nerr);
      end if;
    end loop;
    file_close(f);

    if nerr = 0 then
      report "RANDOM CROSS-CHECK PASSED: " & integer'image(ncases) & " cases, " & integer'image(nchecked)
             & " FA values bit-identical, B = " & integer'image(B_ENG);
    else
      report "RANDOM CROSS-CHECK FAILED: " & integer'image(nerr) & " mismatches" severity error;
    end if;
    done <= true;
    wait;
  end process;
end architecture;
