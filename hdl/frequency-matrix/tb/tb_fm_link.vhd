-- Testbench: two chips connected by the value link in a ring (port 0 each way).
-- Chip A (id 1): FA0 = C1 (12 345 Hz), exported as global value 7 on TX port 0.
-- Chip B (id 2): route[7] -> import slot 3 and forward on TX port 0 (back to A,
-- which drops its own packet). B FA0 = 2 x import slot 3.
-- Then A's C1 is changed to 20 000 Hz (copy, edit, commit) and B must follow.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;
use work.fm_tb_pkg.all;

entity tb_fm_link is
end entity;

architecture sim of tb_fm_link is
  constant N_IN  : natural := 64;
  constant N_OUT : natural := 16;
  constant N_IMP : natural := 16;
  constant FA_B  : natural := IN_BASE + N_IN + N_IMP;  -- 96
  constant IMP_B : natural := IN_BASE + N_IN;          -- 80

  signal clk  : std_logic := '0';
  signal rst_n : std_logic := '0';
  signal done : boolean := false;
  signal a_in, b_in : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal a_out, b_out, a_oe, b_oe : std_logic_vector(N_OUT-1 downto 0);
  signal a_sclk, a_cs, a_mosi, a_miso : std_logic := '0';
  signal b_sclk, b_cs, b_mosi, b_miso : std_logic := '0';
  signal a_ioi, a_ioo, a_iooe, b_ioi, b_ioo, b_iooe : std_logic_vector(3 downto 0);
  signal a_irq, b_irq : std_logic;
begin
  clk <= not clk after TCLK / 2 when not done;
  a_ioi <= "000" & a_mosi; a_miso <= a_ioo(1) when a_iooe(1) = '1' else '0';
  b_ioi <= "000" & b_mosi; b_miso <= b_ioo(1) when b_iooe(1) = '1' else '0';

  -- ring wiring: A TX port 0 (outputs 13..15) -> B RX port 0 (inputs 61..63), and back
  b_in(63 downto 61) <= a_out(15 downto 13) when a_oe(13) = '1' else "000";
  a_in(63 downto 61) <= b_out(15 downto 13) when b_oe(13) = '1' else "000";

  chip_a : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => 16, B => 2, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 8)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => rst_n, in_pins => a_in,
              out_pins => a_out, out_oe => a_oe, spi_sclk => a_sclk, spi_cs_n => a_cs,
              spi_io_in => a_ioi, spi_io_out => a_ioo, spi_io_oe => a_iooe,
              update_pin => '0', sync_pin => '0', boot_pin => '0', irq => a_irq);
  chip_b : entity work.fm_chip
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => 16, B => 2, N_IMP => N_IMP, N_EXP => 8,
                 N_ROUTE => 64, N_LEV => 8)
    port map (clk_ref => clk, pll_bypass => '1', rst_n => rst_n, in_pins => b_in,
              out_pins => b_out, out_oe => b_oe, spi_sclk => b_sclk, spi_cs_n => b_cs,
              spi_io_in => b_ioi, spi_io_out => b_ioo, spi_io_oe => b_iooe,
              update_pin => '0', sync_pin => '0', boot_pin => '0', irq => b_irq);

  main : process
    variable v : val_t;
    variable w : word_array(0 to 0);
    variable nerr : natural := 0;
    constant MODE_LINK : natural := 16#00010100#;   -- TX port 0 (bit 8), RX port 0 (bit 16)
  begin
    a_cs <= '1'; b_cs <= '1';
    wait for 100 ns; rst_n <= '1'; wait for 200 ns;
    -- chip A
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_CHIP, w32(1));
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_MODE, w32(MODE_LINK));
    write_c(a_sclk, a_cs, a_mosi, a_miso, 1, hz_to_step(12345.0));
    write_fa(a_sclk, a_cs, a_mosi, a_miso, 0, SRC_CONST_LO, (0 => SRC_C_BASE));   -- FA0 = C1
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_SCHED, w32(0));
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_LEVEND, w32(1));
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_NLEV, w32(1));
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_EXP, w32(7 * 65536 + FA_B));          -- FA0 as global 7
    spi_write1(a_sclk, a_cs, a_mosi, a_miso, R_EXPM, w32(16#101#));                  -- valid, port 0
    -- chip B
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_CHIP, w32(2));
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_MODE, w32(MODE_LINK));
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_ROUTE + 7, w32(3 * 65536 + 16#101#)); -- import slot 3, forward port 0
    write_fa(b_sclk, b_cs, b_mosi, b_miso, 0, SRC_CONST_LO, (IMP_B + 3, IMP_B + 3)); -- FA0 = 2 x import 3
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_SCHED, w32(0));
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_LEVEND, w32(1));
    spi_write1(b_sclk, b_cs, b_mosi, b_miso, R_NLEV, w32(1));
    -- commit both
    spi_cmd(b_sclk, b_cs, b_mosi, b_miso, x"10");
    spi_cmd(a_sclk, a_cs, a_mosi, a_miso, x"10");
    wait for 10 us;
    read_value(b_sclk, b_cs, b_mosi, b_miso, IMP_B + 3, v);
    report "B import slot 3 = " & real'image(step_to_hz(v)) & " Hz";
    read_value(b_sclk, b_cs, b_mosi, b_miso, FA_B + 0, v);
    report "B FA0 = " & real'image(step_to_hz(v)) & " Hz";
    if v /= resize(2 * hz_to_step(12345.0), VAL_W) then nerr := nerr + 1; report "link value wrong" severity error; end if;

    -- change C1 on A: copy active -> shadow, edit, commit
    spi_cmd(a_sclk, a_cs, a_mosi, a_miso, x"11");
    loop
      wait for 2 us;
      spi_read(a_sclk, a_cs, a_mosi, a_miso, R_STATUS, w);
      exit when w(0)(3) = '0';
    end loop;
    write_c(a_sclk, a_cs, a_mosi, a_miso, 1, hz_to_step(20000.0));
    spi_cmd(a_sclk, a_cs, a_mosi, a_miso, x"10");
    wait for 10 us;
    read_value(b_sclk, b_cs, b_mosi, b_miso, FA_B + 0, v);
    report "B FA0 after update = " & real'image(step_to_hz(v)) & " Hz";
    if v /= resize(2 * hz_to_step(20000.0), VAL_W) then nerr := nerr + 1; report "link update wrong" severity error; end if;

    spi_read(a_sclk, a_cs, a_mosi, a_miso, R_STATUS, w);
    if w(0)(4) = '1' then nerr := nerr + 1; report "A link error" severity error; end if;
    spi_read(b_sclk, b_cs, b_mosi, b_miso, R_STATUS, w);
    if w(0)(4) = '1' then nerr := nerr + 1; report "B link error" severity error; end if;
    if nerr = 0 then report "ALL LINK TESTS PASSED"; else report integer'image(nerr) & " LINK TEST(S) FAILED" severity error; end if;
    done <= true;
    wait;
  end process;
end architecture;
