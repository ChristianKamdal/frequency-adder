-- Testbench: features not covered by the other testbenches.
--   T1 free-running passes and loops (integrator, one pass per commit, loop flag)
--   T2 SYNC pin and "sync now": output NCOs that follow SYNC line up exactly
--   T3 IRQ pin on the loop error
--   T4 quad SPI: write, commit, read back values and list words with 4 data lines
--   T5 copy command on chip B while the value link carries a packet every pass,
--      with a cable delay and clock/data skew on the link wires
--   T6 reset in the middle of operation: outputs high-Z, values cleared, no passes
-- Chip A sends on TX port 0 to chip B RX port 0 (one way).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;
use work.fm_tb_pkg.all;

entity tb_fm_features is
  generic (CABLE_DELAY_PS : natural := 3000; SKEW_PS : integer := 400);   -- data later than clock by SKEW
end entity;

architecture sim of tb_fm_features is
  constant N_IN  : natural := 64;
  constant N_OUT : natural := 16;
  constant N_IMP : natural := 16;
  constant M     : natural := 16;
  constant IMP_B : natural := IN_BASE + N_IN;          -- 80
  constant FA_B  : natural := IMP_B + N_IMP;           -- 96
  constant C1    : natural := SRC_C_BASE;
  constant C2    : natural := SRC_C_BASE + 1;
  constant MODE_FREE  : natural := 1;
  constant MODE_LOOPS : natural := 2;
  constant MODE_TX0   : natural := 16#100#;
  constant MODE_RX0   : natural := 16#10000#;
  constant CABLE_DELAY : time := CABLE_DELAY_PS * 1 ps;
  constant SKEW        : time := SKEW_PS * 1 ps;

  signal clk  : std_logic := '0';
  signal a_rst_n, b_rst_n : std_logic := '0';
  signal done : boolean := false;
  signal a_in, b_in : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal a_out, b_out, a_oe, b_oe : std_logic_vector(N_OUT-1 downto 0);
  signal a_sclk, a_cs, a_mosi, a_miso : std_logic := '0';
  signal b_sclk, b_cs : std_logic := '0';
  signal a_ioi, a_ioo, a_iooe, b_ioo, b_iooe : std_logic_vector(3 downto 0);
  signal b_ioi : std_logic_vector(3 downto 0) := (others => '0');
  signal a_irq, b_irq : std_logic;
  signal a_sync : std_logic := '0';
  signal link_clk, link_d0, link_d1 : std_logic := '0';
begin
  clk <= not clk after TCLK / 2 when not done;
  a_ioi <= "000" & a_mosi; a_miso <= a_ioo(1) when a_iooe(1) = '1' else '0';

  -- link A TX0 (outputs 13..15) -> B RX0 (inputs 61..63): cable delay, data later than clock by SKEW
  link_clk <= a_out(13) and a_oe(13);
  link_d0  <= a_out(14) and a_oe(14);
  link_d1  <= a_out(15) and a_oe(15);
  b_in(61) <= transport link_clk after CABLE_DELAY;
  b_in(62) <= transport link_d0 after CABLE_DELAY + SKEW;
  b_in(63) <= transport link_d1 after CABLE_DELAY + SKEW;

  chip_a : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => 2, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 8)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => a_rst_n, in_pins => a_in,
              out_pins => a_out, out_oe => a_oe, spi_sclk => a_sclk, spi_cs_n => a_cs,
              spi_io_in => a_ioi, spi_io_out => a_ioo, spi_io_oe => a_iooe,
              update_pin => '0', sync_pin => a_sync, boot_pin => '0', irq => a_irq);
  chip_b : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => 2, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 8)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => b_rst_n, in_pins => b_in,
              out_pins => b_out, out_oe => b_oe, spi_sclk => b_sclk, spi_cs_n => b_cs,
              spi_io_in => b_ioi, spi_io_out => b_ioo, spi_io_oe => b_iooe,
              update_pin => '0', sync_pin => '0', boot_pin => '0', irq => b_irq);

  main : process
    variable nerr : natural := 0;
    variable v, v1, v2, c, k_fs : val_t;
    variable w : word_t;
    variable ws : word_array(0 to 0);
    variable mism, cnt : natural;

    procedure fail(msg : string) is
    begin
      nerr := nerr + 1; report msg severity error;
    end procedure;
    -- chip A, single SPI
    procedure awr(addr : natural; d : word_t) is begin spi_write1(a_sclk, a_cs, a_mosi, a_miso, addr, d); end procedure;
    procedure acmd(code : std_logic_vector(7 downto 0)) is begin spi_cmd(a_sclk, a_cs, a_mosi, a_miso, code); end procedure;
    procedure afa(fa, asrc : natural; srcs : nat_array) is begin write_fa(a_sclk, a_cs, a_mosi, a_miso, fa, asrc, srcs); end procedure;
    procedure aval(src : natural; vv : out val_t) is begin read_value(a_sclk, a_cs, a_mosi, a_miso, src, vv); end procedure;
    procedure ard(addr : natural; d : out word_t) is
      variable r1 : word_array(0 to 0);
    begin
      spi_read(a_sclk, a_cs, a_mosi, a_miso, addr, r1); d := r1(0);
    end procedure;
    procedure a_idle is
      variable s : word_t;
    begin
      loop
        wait for 2 us; ard(R_STATUS, s);
        exit when s(5) = '0' and s(2) = '0' and s(3) = '0';
      end loop;
    end procedure;

    -- chip B: SPI with 1 or 4 data lines (mode 0, MSB / MSB nibble first)
    variable bquad : boolean := false;
    procedure bx(bits_in : std_logic_vector; bits_out : out std_logic_vector) is
      variable o : std_logic_vector(bits_in'length-1 downto 0);
      alias bi : std_logic_vector(bits_in'length-1 downto 0) is bits_in;
      variable i : integer;
    begin
      if bquad then
        i := bi'length - 1;
        while i >= 0 loop
          b_ioi <= bi(i downto i - 3);
          wait for TH; b_sclk <= '1';
          o(i downto i - 3) := b_ioo;
          wait for TH; b_sclk <= '0';
          i := i - 4;
        end loop;
      else
        for j in bi'length - 1 downto 0 loop
          b_ioi <= "000" & bi(j);
          wait for TH; b_sclk <= '1';
          o(j) := b_ioo(1);
          wait for TH; b_sclk <= '0';
        end loop;
      end if;
      bits_out := o;
    end procedure;
    procedure bcmd(code : std_logic_vector(7 downto 0)) is
      variable d8 : std_logic_vector(7 downto 0);
    begin
      b_cs <= '0'; wait for TH; bx(code, d8); wait for TH; b_cs <= '1'; wait for 4 * TH;
    end procedure;
    procedure bwrs(addr : natural; words : word_array) is
      variable d8 : std_logic_vector(7 downto 0);
      variable d24 : std_logic_vector(23 downto 0);
      variable d32 : std_logic_vector(31 downto 0);
    begin
      b_cs <= '0'; wait for TH;
      bx(x"02", d8); bx(std_logic_vector(to_unsigned(addr, 24)), d24);
      for i in words'range loop bx(words(i), d32); end loop;
      wait for TH; b_cs <= '1'; wait for 4 * TH;
    end procedure;
    procedure bwr(addr : natural; d : word_t) is
      variable ww : word_array(0 to 0);
    begin
      ww(0) := d; bwrs(addr, ww);
    end procedure;
    procedure brd(addr : natural; d : out word_t) is
      variable d8 : std_logic_vector(7 downto 0);
      variable d24 : std_logic_vector(23 downto 0);
    begin
      b_cs <= '0'; wait for TH;
      bx(x"03", d8); bx(std_logic_vector(to_unsigned(addr, 24)), d24); bx(x"00", d8);
      bx(x"00000000", d);
      wait for TH; b_cs <= '1'; wait for 4 * TH;
    end procedure;
    procedure bval(src : natural; vv : out val_t) is
      variable lo, hi : word_t;
    begin
      brd(R_VLO + src, lo); brd(R_VHI + src, hi);
      vv := unsigned(hi(15 downto 0)) & unsigned(lo);
    end procedure;
    procedure bc(idx : natural; vv : val_t) is
      variable ww : word_array(0 to 1);
    begin
      ww(0) := std_logic_vector(vv(31 downto 0));
      ww(1) := x"0000" & std_logic_vector(vv(47 downto 32));
      bwrs(R_C + 2 * (idx - 1), ww);
    end procedure;
    procedure bfa(fa, asrc : natural; srcs : nat_array) is
      variable ww : word_array(0 to srcs'length);
      variable j : natural := 1;
    begin
      ww(0) := hdr(srcs'length, asrc);
      for i in srcs'range loop ww(j) := w32(srcs(i)); j := j + 1; end loop;
      bwrs(R_LIST + fa * LIST_LEN, ww);
    end procedure;
    procedure b_idle is
      variable s : word_t;
    begin
      loop
        wait for 2 us; brd(R_STATUS, s);
        exit when s(5) = '0' and s(2) = '0' and s(3) = '0';
      end loop;
    end procedure;

    -- count clocks in which outputs x and y of chip A differ, over n clocks
    procedure differ(x, y, n : natural; res : out natural) is
      variable dn : natural := 0;
    begin
      for i in 1 to n loop
        wait until rising_edge(clk);
        if a_out(x) /= a_out(y) then dn := dn + 1; end if;
      end loop;
      res := dn;
    end procedure;
  begin
    a_cs <= '1'; b_cs <= '1';
    wait for 100 ns; a_rst_n <= '1'; b_rst_n <= '1'; wait for 2 us;
    k_fs := full_scale(100);
    c := hz_to_step(1000.0);

    -- ================= T1 loops and free-running passes (chip A) =================
    -- T1a: loops allowed, passes only on change: FA0 = FA0 + C1 adds C1 once per commit
    write_c(a_sclk, a_cs, a_mosi, a_miso, 1, c);
    afa(0, SRC_CONST_LO, (FA_B + 0, C1));
    awr(R_SCHED, w32(0)); awr(R_LEVEND, w32(1)); awr(R_NLEV, w32(1));
    awr(R_MODE, w32(MODE_LOOPS));
    acmd(x"10"); a_idle;
    acmd(x"11"); a_idle;                       -- copy: both banks hold the same configuration
    aval(FA_B, v1);
    acmd(x"10"); a_idle;                       -- commit without changes: one more pass
    acmd(x"10"); a_idle;
    aval(FA_B, v2);
    if v2 - v1 /= resize(2 * c, VAL_W) then
      fail("T1a: two commits should add 2 x C1, got " & real'image(step_to_hz(v2 - v1)) & " Hz");
    else report "T1a: one pass per commit, integrator adds C1 per pass: ok"; end if;
    ard(R_STATUS, w);
    if w(1) = '1' then fail("T1a: loop error although loops are allowed"); end if;
    -- T1b: free-running: the integrator runs until it reaches full scale K
    awr(R_MODE, w32(MODE_LOOPS + MODE_FREE)); acmd(x"10");
    wait for 5 us; aval(FA_B, v1); wait for 5 us; aval(FA_B, v2);
    if not (v2 > v1 and to_integer((v2 - v1) mod c) = 0) then
      fail("T1b: free-running integrator not increasing in steps of C1");
    else report "T1b: free-running: +" & integer'image(to_integer((v2 - v1) / c)) & " passes in ~10 us: ok"; end if;
    wait for 300 us; aval(FA_B, v);
    if v /= k_fs then fail("T1b: integrator should stop at K") ; else report "T1b: integrator clamps at K: ok"; end if;
    -- T1c / T3: loops not allowed: the FA0 entry reads 0, loop flag and IRQ
    awr(16#000007#, w32(2));                   -- IRQ mask: loop error
    acmd(x"11"); a_idle;
    awr(R_MODE, w32(MODE_FREE)); acmd(x"10"); a_idle;
    aval(FA_B, v);
    if v /= c then fail("T1c: with loops off FA0 should be C1"); else report "T1c: loop entry reads 0: ok"; end if;
    ard(R_STATUS, w);
    if w(1) /= '1' then fail("T1c: loop flag not set"); end if;
    if a_irq /= '1' then fail("T3: IRQ not raised on loop error"); else report "T3: IRQ raised on loop error: ok"; end if;
    -- remove the loop, clear the status: IRQ goes low
    acmd(x"11"); a_idle;
    afa(0, SRC_CONST_LO, (0 => C1));
    awr(R_MODE, w32(0)); acmd(x"10"); a_idle;
    acmd(x"30"); wait for 1 us;
    if a_irq /= '0' then fail("T3: IRQ still high after clear"); else report "T3: IRQ cleared: ok"; end if;

    -- ================= T2 SYNC (chip A) =================
    -- FA3 = 123.456 kHz; output 0 follows SYNC first, outputs 1 (follow) and 2 (no follow) later
    acmd(x"11"); a_idle;
    write_c(a_sclk, a_cs, a_mosi, a_miso, 2, hz_to_step(123456.0));
    afa(3, SRC_CONST_LO, (0 => C2));
    awr(R_SCHED, w32(3)); awr(R_LEVEND, w32(1)); awr(R_NLEV, w32(1));
    awr(R_OUTCFG + 0, w32(16#30000# + FA_B + 3));
    acmd(x"10"); a_idle;
    wait for 3.3 us;
    acmd(x"11"); a_idle;
    awr(R_OUTCFG + 1, w32(16#30000# + FA_B + 3));
    awr(R_OUTCFG + 2, w32(16#10000# + FA_B + 3));
    acmd(x"10"); a_idle;
    differ(0, 1, 4000, mism);
    report "T2: before SYNC outputs 0 and 1 differ in " & integer'image(mism) & " of 4000 clocks";
    if mism = 0 then fail("T2: outputs should be out of phase before SYNC"); end if;
    a_sync <= '1'; wait for 100 ns; a_sync <= '0'; wait for 100 ns;
    differ(0, 1, 4000, mism);
    if mism /= 0 then fail("T2: after SYNC outputs 0 and 1 differ in " & integer'image(mism) & " clocks");
    else report "T2: after the SYNC pin outputs 0 and 1 are identical: ok"; end if;
    differ(0, 2, 4000, cnt);
    if cnt = 0 then fail("T2: output 2 (no follow) should keep its own phase");
    else report "T2: output 2 (no follow SYNC) keeps its phase: ok"; end if;
    -- put output 1 out of phase again (source off for a while), then "sync now" over SPI
    acmd(x"11"); a_idle; awr(R_OUTCFG + 1, w32(16#30000#)); acmd(x"10"); a_idle;
    wait for 2.7 us;
    acmd(x"11"); a_idle; awr(R_OUTCFG + 1, w32(16#30000# + FA_B + 3)); acmd(x"10"); a_idle;
    differ(0, 1, 4000, mism);
    if mism = 0 then fail("T2: outputs should be out of phase again"); end if;
    acmd(x"20"); wait for 100 ns;
    differ(0, 1, 4000, mism);
    if mism /= 0 then fail("T2: after sync-now outputs 0 and 1 differ"); else report "T2: SPI sync-now: ok"; end if;

    -- ================= T4 quad SPI (chip B) =================
    bcmd(x"40"); bquad := true;                 -- quad on (sent with one line)
    bc(1, hz_to_step(777.0)); bc(2, hz_to_step(5000.0));
    bfa(0, SRC_CONST_LO, (C1, C1, C2));         -- 2 x 777 + 5000 Hz
    bwr(R_SCHED, w32(0)); bwr(R_LEVEND, w32(1)); bwr(R_NLEV, w32(1));
    bcmd(x"10"); b_idle;
    bval(FA_B, v);
    if v /= resize(2 * hz_to_step(777.0) + hz_to_step(5000.0), VAL_W) then fail("T4: quad value wrong");
    else report "T4: quad write / commit / value read: ok"; end if;
    bcmd(x"11"); b_idle;
    brd(R_LIST + 0, w);
    if w /= hdr(3, SRC_CONST_LO) then fail("T4: quad list header readback wrong: " & to_hstring(w)); end if;
    brd(R_LIST + 3, w);
    if w /= w32(C2) then fail("T4: quad list entry readback wrong: " & to_hstring(w));
    else report "T4: quad list readback (after copy): ok"; end if;
    bcmd(x"41"); bquad := false;                -- quad off (sent with four lines)
    brd(0, w);
    if w /= x"464D0001" then fail("T4: single-line ID after quad off wrong"); else report "T4: back to one line: ok"; end if;

    -- ================= T5 copy on B while the link is busy =================
    -- A: FA0 = FA0 + C1 (1 Hz) free-running, exported as global id 5 on TX0: a new value every pass
    acmd(x"11"); a_idle;
    write_c(a_sclk, a_cs, a_mosi, a_miso, 1, hz_to_step(1.0));
    afa(0, SRC_CONST_LO, (FA_B + 0, C1));
    awr(R_SCHED, w32(0)); awr(R_LEVEND, w32(1)); awr(R_NLEV, w32(1));
    for o in 0 to 2 loop awr(R_OUTCFG + o, w32(0)); end loop;
    awr(R_CHIP, w32(1));
    awr(R_EXP, w32(5 * 65536 + FA_B)); awr(R_EXPM, w32(16#101#));
    -- B: route id 5 -> import slot 2; FA0 = import 2
    bwr(R_CHIP, w32(2)); bwr(R_MODE, w32(MODE_RX0));
    bwr(R_ROUTE + 5, w32(2 * 65536 + 16#100#));
    bfa(0, SRC_CONST_LO, (0 => IMP_B + 2));
    bcmd(x"10"); b_idle;
    bcmd(x"30");
    awr(R_MODE, w32(MODE_LOOPS + MODE_FREE + MODE_TX0)); acmd(x"10");
    wait for 20 us;
    bval(FA_B, v1);
    if v1 = 0 then fail("T5: B receives nothing over the link (cable delay " & time'image(CABLE_DELAY) & ")"); end if;
    brd(R_STATUS, w);
    report "T5: link running with cable delay " & time'image(CABLE_DELAY) & " and skew " & time'image(SKEW)
           & ", B FA0 = " & real'image(step_to_hz(v1)) & " Hz, link error before copy = " & std_logic'image(w(4));
    if w(4) = '1' then fail("T5: link error before the copy"); end if;
    bcmd(x"11"); b_idle;
    bval(FA_B, v2);
    brd(R_STATUS, w);
    report "T5: after a copy on B during traffic: B FA0 = " & real'image(step_to_hz(v2)) & " Hz, link error = " & std_logic'image(w(4));
    if v2 <= v1 then fail("T5: B stopped following after the copy"); end if;
    if w(4) = '1' then fail("T5: packets lost (receive overflow) while B was copying"); end if;

    -- ================= T6 reset during operation (chip A) =================
    awr(R_OUTCFG + 0, w32(16#10000# + FA_B + 0)); acmd(x"10"); wait for 5 us;
    a_rst_n <= '0'; wait for 200 ns; a_rst_n <= '1'; wait for 5 us;
    if a_oe /= (a_oe'range => '0') then fail("T6: outputs not high-Z after reset (oe = " & to_hstring(a_oe) & ")");
    else report "T6: outputs high-Z after reset: ok"; end if;
    aval(FA_B, v1); wait for 10 us; aval(FA_B, v2);
    if v1 /= 0 or v2 /= 0 then fail("T6: FA values not 0 / passes still running after reset ("
                                     & real'image(step_to_hz(v2)) & " Hz)");
    else report "T6: values cleared, no passes after reset: ok"; end if;
    ard(R_STATUS, w);
    if w /= x"00000000" then fail("T6: status after reset = " & to_hstring(w)); end if;

    if nerr = 0 then report "ALL FEATURE TESTS PASSED";
    else report integer'image(nerr) & " FEATURE TEST(S) FAILED" severity error; end if;
    done <= true;
    wait;
  end process;
end architecture;
