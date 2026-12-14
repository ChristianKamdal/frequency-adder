-- Testbench: one chip, small generics.
--   A: 8-bit level input -> value (output 1) and inverse 255 - v (output 2), C1..C8 = 1..128 Hz
--   B: 100 kHz input -> 3x (FA on three inputs) -> 300 kHz on output 3
--   D: raw pass-through (output 4), constant high (output 5), high-Z when not enabled
--   C: band detector 43.5-44.5 kHz (15 FAs), second configuration in the other bank
--   copy command check, no loop errors
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use work.fm_pkg.all;
use work.fm_tb_pkg.all;

entity tb_fm_examples is
  generic (G_DIV_STEPS : positive := 4);
end entity;

architecture sim of tb_fm_examples is
  constant N_IN  : natural := 64;
  constant N_OUT : natural := 16;
  constant M     : natural := 64;
  constant N_IMP : natural := 16;
  constant IMP_B : natural := IN_BASE + N_IN;     -- 80
  constant FA_B  : natural := IMP_B + N_IMP;      -- 96
  function inp(i : natural) return natural is begin return IN_BASE + i; end function;
  function fa(i : natural) return natural is begin return FA_B + i; end function;
  function cs(c : natural) return natural is begin return SRC_C_BASE + c - 1; end function;

  signal clk      : std_logic := '0';
  signal rst_n    : std_logic := '0';
  signal in_pins  : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal out_pins, out_oe : std_logic_vector(N_OUT-1 downto 0);
  signal sclk, cs_n, mosi : std_logic := '0';
  signal miso     : std_logic;
  signal io_in, io_out, io_oe : std_logic_vector(3 downto 0);
  signal update_pin, sync_pin, irq : std_logic := '0';
  signal done     : boolean := false;

  -- square-wave generators on inputs 8 and 9
  signal f8, f9   : real := 0.0;
  signal errors   : natural := 0;
begin
  clk <= not clk after TCLK / 2 when not done;
  io_in <= "000" & mosi;
  miso <= io_out(1) when io_oe(1) = '1' else '0';

  dut : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => 2, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 16, N_TX => 5, N_RX => 8, DIV_STEPS => G_DIV_STEPS)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => rst_n, in_pins => in_pins,
              out_pins => out_pins, out_oe => out_oe, spi_sclk => sclk, spi_cs_n => cs_n,
              spi_io_in => io_in, spi_io_out => io_out, spi_io_oe => io_oe,
              update_pin => update_pin, sync_pin => sync_pin, boot_pin => '0', irq => irq);

  gen8 : process
    variable f : real;
  begin
    f := f8;
    if done then
      wait;
    elsif f > 0.0 then
      in_pins(8) <= '1'; wait for (0.5 / f) * 1 sec;
      in_pins(8) <= '0'; wait for (0.5 / f) * 1 sec;
    else
      in_pins(8) <= '0'; wait on f8;
    end if;
  end process;

  gen9 : process
    variable f : real;
  begin
    f := f9;
    if done then
      wait;
    elsif f > 0.0 then
      in_pins(9) <= '1'; wait for (0.5 / f) * 1 sec;
      in_pins(9) <= '0'; wait for (0.5 / f) * 1 sec;
    else
      in_pins(9) <= '0'; wait on f9;
    end if;
  end process;

  main : process
    variable v, ve, v2, k_fs, sum_all : val_t;
    variable rd : word_array(0 to 0);
    variable nerr : natural := 0;
    variable edges : natural;
    variable lev_end : word_array(0 to 4);
    variable sched : word_array(0 to 28);
    variable c_steps : val_array(1 to 8);
    variable tests : nat_array(0 to 5) := (0, 1, 85, 170, 255, 37);
    variable fa_list : nat_array(0 to 7);

    procedure check(name : string; got, exp : val_t) is
    begin
      if got = exp then
        report name & ": ok (" & integer'image(to_integer(got(30 downto 0))) & " lsb)";
      else
        report name & ": MISMATCH got " & real'image(step_to_hz(got)) & " Hz, expected "
               & real'image(step_to_hz(exp)) & " Hz" severity error;
        nerr := nerr + 1;
      end if;
    end procedure;

    -- shorthand wrappers bound to this bus
    procedure wr(addr : natural; w : word_t) is begin spi_write1(sclk, cs_n, mosi, miso, addr, w); end procedure;
    procedure wrs(addr : natural; ws : word_array) is begin spi_write(sclk, cs_n, mosi, miso, addr, ws); end procedure;
    procedure wfa(f : natural; asrc : natural; srcs : nat_array) is begin write_fa(sclk, cs_n, mosi, miso, f, asrc, srcs); end procedure;
    procedure rval(src : natural; vv : out val_t) is begin read_value(sclk, cs_n, mosi, miso, src, vv); end procedure;
    procedure cmd(c : std_logic_vector(7 downto 0)) is begin spi_cmd(sclk, cs_n, mosi, miso, c); end procedure;
    procedure rreg(addr : natural; w : out word_t) is
      variable ws : word_array(0 to 0);
    begin
      spi_read(sclk, cs_n, mosi, miso, addr, ws); w := ws(0);
    end procedure;
    variable w : word_t;
    variable prev : std_logic;
  begin
    cs_n <= '1';
    wait for 100 ns; rst_n <= '1'; wait for 200 ns;

    rreg(0, w);
    if w /= x"464D0001" then report "ID mismatch" severity error; nerr := nerr + 1; else report "ID ok"; end if;

    k_fs := full_scale(100);
    -- ================= configuration 1 (written to the shadow bank) =================
    wr(R_GATE + 0, w32(100000));          -- class 0: 0.5 ms
    wr(R_GATE + 1, w32(2000));            -- class 1: 10 us
    wr(R_GATE + 2, w32(10000));           -- class 2: 50 us
    wr(R_KSHIFT, w32(2));                 -- k = 4
    wr(R_TIMEOUT, w32(0));
    sum_all := (others => '0');
    for c in 1 to 8 loop
      c_steps(c) := hz_to_step(real(2**(c-1)));
      write_c(sclk, cs_n, mosi, miso, c, c_steps(c));
      sum_all := sum_all + c_steps(c);
    end loop;
    for i in 0 to 7 loop wr(R_INCFG + i, x"00000010"); end loop;   -- level used, class 0
    wr(R_INCFG + 8, x"00000001");                                    -- class 1 (10 us)
    -- Example 3 (8-bit, version B), FA ids in calculation order
    wfa(0, SRC_CONST_HI, (0 to -1 => 0));                            -- FA_K = K
    for i in 1 to 8 loop wfa(i, SRC_CONST_HI, (0 => cs(i))); end loop;   -- K - C_i
    wfa(9, SRC_CONST_HI, (cs(1), cs(2), cs(3), cs(4), cs(5), cs(6), cs(7), cs(8)));  -- K - 255 Hz
    for i in 1 to 8 loop wfa(9 + i, inp(i - 1), (0 => fa(0))); end loop;   -- y_i
    for i in 1 to 8 loop wfa(17 + i, SRC_CONST_HI, (fa(i), fa(9 + i))); end loop; -- g_i
    for i in 0 to 7 loop fa_list(i) := fa(18 + i); end loop;
    wfa(26, SRC_CONST_LO, fa_list);                                  -- out1 = v
    wfa(27, SRC_CONST_HI, (fa(26), fa(9)));                          -- out2 = 255 - v
    wfa(28, SRC_CONST_LO, (inp(8), inp(8), inp(8)));                 -- 3 x input 8
    -- schedule: level 0 = 0..9, 28 ; level 1 = 10..17 ; level 2 = 18..25 ; 3 = 26 ; 4 = 27
    for i in 0 to 9 loop sched(i) := w32(i); end loop;
    sched(10) := w32(28);
    for i in 10 to 27 loop sched(i + 1) := w32(i); end loop;
    wrs(R_SCHED, sched);
    lev_end := (w32(11), w32(19), w32(27), w32(28), w32(29));
    wrs(R_LEVEND, lev_end);
    wr(R_NLEV, w32(5));
    -- outputs: src, bit16 = oe, bit17 = follow SYNC
    wr(R_OUTCFG + 0, w32(16#10000# + fa(26)));
    wr(R_OUTCFG + 1, w32(16#10000# + fa(27)));
    wr(R_OUTCFG + 2, w32(16#30000# + fa(28)));
    wr(R_OUTCFG + 3, w32(16#10000# + inp(10)));                      -- raw pass-through
    wr(R_OUTCFG + 4, w32(16#10000# + SRC_CONST_HI));
    cmd(x"10");                                                       -- commit
    wait for 2 us;

    -- ================= A: 8-bit example =================
    for t in tests'range loop
      in_pins(7 downto 0) <= std_logic_vector(to_unsigned(tests(t), 8));
      wait for 3 us;
      ve := (others => '0');
      for b in 0 to 7 loop
        if ((tests(t) / 2**b) mod 2) = 1 then ve := ve + c_steps(b + 1); end if;
      end loop;
      rval(fa(26), v);  check("A out1 v=" & integer'image(tests(t)), v, ve);
      rval(fa(27), v2); check("A out2 255-v", v2, sum_all - ve);
    end loop;

    -- ================= B: 3 x 100 kHz =================
    f8 <= 100.0e3;
    wait for 60 us;
    rval(fa(28), v);
    check("B 3 x 100 kHz", v, resize(3 * hz_to_step(100.0e3, false), VAL_W));
    edges := 0; prev := out_pins(2);
    for i in 1 to 20000 loop                     -- 100 us
      wait until rising_edge(clk);
      if out_pins(2) = '1' and prev = '0' then edges := edges + 1; end if;
      prev := out_pins(2);
    end loop;
    report "B output 3 rising edges in 100 us: " & integer'image(edges) & " (expect ~30)";
    if edges < 29 or edges > 31 then nerr := nerr + 1; report "B edge count wrong" severity error; end if;

    -- ================= D: pass-through, constant high, high-Z =================
    in_pins(10) <= '1'; wait for 20 ns;
    if out_pins(3) /= '1' then nerr := nerr + 1; report "D pass-through high failed" severity error; end if;
    in_pins(10) <= '0'; wait for 20 ns;
    if out_pins(3) /= '0' then nerr := nerr + 1; report "D pass-through low failed" severity error; end if;
    if out_pins(4) /= '1' or out_oe(4) /= '1' then nerr := nerr + 1; report "D const high failed" severity error; end if;
    if out_oe(6) /= '0' then nerr := nerr + 1; report "D unused output not high-Z" severity error; end if;
    report "D pass-through / const / high-Z checked";

    -- ================= C: band detector (configuration 2, other bank) =================
    f8 <= 0.0;
    wr(R_GATE + 2, w32(10000));
    wr(R_KSHIFT, w32(2));
    write_c(sclk, cs_n, mosi, miso, 1, hz_to_step(43.5e3));
    write_c(sclk, cs_n, mosi, miso, 2, hz_to_step(44.5e3));
    wr(R_INCFG + 9, x"00000002");                                    -- class 2: 50 us
    wfa(0, SRC_CONST_HI, (0 => inp(9)));                              -- K - f
    wfa(1, SRC_CONST_HI, (cs(1), fa(0)));                             -- f - lo
    for i in 2 to 5 loop wfa(i, SRC_CONST_LO, (0 to 62 => fa(i - 1))); end loop;  -- gain -> above
    wfa(6, SRC_CONST_HI, (0 => cs(2)));                               -- K - hi
    wfa(7, SRC_CONST_HI, (inp(9), fa(6)));                            -- hi - f
    for i in 8 to 11 loop wfa(i, SRC_CONST_LO, (0 to 62 => fa(i - 1))); end loop; -- gain -> below
    wfa(12, SRC_CONST_HI, (0 => fa(5)));                              -- NOT above
    wfa(13, SRC_CONST_HI, (0 => fa(11)));                             -- NOT below
    wfa(14, SRC_CONST_HI, (fa(12), fa(13)));                          -- in band
    wrs(R_SCHED, (w32(0), w32(6), w32(1), w32(7), w32(2), w32(8), w32(3), w32(9),
                  w32(4), w32(10), w32(5), w32(11), w32(12), w32(13), w32(14)));
    wrs(R_LEVEND, (w32(2), w32(4), w32(6), w32(8), w32(10), w32(12), w32(14), w32(15)));
    wr(R_NLEV, w32(8));
    wr(R_OUTCFG + 0, w32(16#10000# + fa(14)));
    for o in 1 to 4 loop wr(R_OUTCFG + o, w32(0)); end loop;
    cmd(x"10");
    for t in 0 to 2 loop
      case t is
        when 0 => f9 <= 44.0e3;
        when 1 => f9 <= 46.0e3;
        when others => f9 <= 43.0e3;
      end case;
      wait for 200 us;
      rval(inp(9), v);
      rval(fa(14), v2);
      report "C input " & real'image(step_to_hz(v)) & " Hz -> detector " & real'image(step_to_hz(v2)) & " Hz";
      if (t = 0 and v2 /= k_fs) or (t /= 0 and v2 /= 0) then
        nerr := nerr + 1; report "C band detector wrong" severity error;
      end if;
    end loop;

    -- ================= copy command =================
    cmd(x"11");
    loop                                              -- wait until the copy is finished
      wait for 5 us;
      rreg(R_STATUS, w);
      exit when w(3) = '0';
    end loop;
    rreg(R_OUTCFG + 0, w);
    if w /= w32(16#10000# + fa(14)) then nerr := nerr + 1; report "copy active->shadow failed" severity error;
    else report "copy active->shadow ok"; end if;

    -- ================= status =================
    rreg(R_STATUS, w);
    if w(1) = '1' then nerr := nerr + 1; report "loop error flagged" severity error; end if;
    report "status = " & to_hstring(w);

    if nerr = 0 then report "ALL TESTS PASSED"; else report integer'image(nerr) & " TEST(S) FAILED" severity error; end if;
    done <= true;
    wait;
  end process;
end architecture;
