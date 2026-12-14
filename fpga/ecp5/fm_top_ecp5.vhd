-- Frequency matrix prototype on a Lattice ECP5-45F board.
--
-- 8 signal inputs, 4 signal outputs, 32 FAs, 2 engines, one value-link port each way.
-- Core clock 20 MHz from the board's 25 MHz oscillator through the ECP5 PLL
-- (pll_25_20.v). FULL_SCALE_DIV = 10 keeps the full scale K = 20 MHz / 10 = 2 MHz.
-- Frequency values are NCO steps of the 20 MHz core clock: step = f * 2^48 / 20e6.
--
-- Pins: see board.lpf. The SPI data lines are bidirectional (quad mode).
library ieee;
use ieee.std_logic_1164.all;

entity fm_top_ecp5 is
  port (
    clk_25mhz : in    std_logic;                     -- board oscillator
    btn_rst_n : in    std_logic;                     -- reset button, low = reset
    fin       : in    std_logic_vector(7 downto 0);  -- frequency inputs (3.3 V)
    fout      : out   std_logic_vector(3 downto 0);  -- frequency outputs (high-Z until configured)
    spi_sclk  : in    std_logic;
    spi_cs_n  : in    std_logic;
    spi_io    : inout std_logic_vector(3 downto 0);  -- IO0 = MOSI, IO1 = MISO in single mode
    update    : in    std_logic;                     -- commit pulse (optional, tie low)
    sync      : in    std_logic;                     -- SYNC (optional, tie low)
    irq       : out   std_logic;
    led       : out   std_logic_vector(1 downto 0)   -- 0: PLL locked, 1: IRQ
  );
end entity;

architecture rtl of fm_top_ecp5 is
  component pll is
    port (clkin : in std_logic; clkout0 : out std_logic; locked : out std_logic);
  end component;

  signal clk, locked, rst_n, irq_i : std_logic;
  signal out_v, out_oe : std_logic_vector(3 downto 0);
  signal io_in, io_out, io_oe : std_logic_vector(3 downto 0);
begin
  u_pll : pll port map (clkin => clk_25mhz, clkout0 => clk, locked => locked);

  rst_n <= btn_rst_n and locked;

  u_chip : entity work.fm_chip
    generic map (
      N_IN => 8, N_OUT => 4, M => 32, B => 2, N_IMP => 4, N_EXP => 4, N_ROUTE => 16, N_LEV => 16,
      N_TX => 1, N_RX => 1, FULL_SCALE_DIV => 10, DIV_STEPS => 1)
    port map (
      clk_ref => clk, pll_bypass => '1', rst_n => rst_n,
      in_pins => fin, out_pins => out_v, out_oe => out_oe,
      spi_sclk => spi_sclk, spi_cs_n => spi_cs_n,
      spi_io_in => io_in, spi_io_out => io_out, spi_io_oe => io_oe,
      update_pin => update, sync_pin => sync, boot_pin => '0', irq => irq_i);

  g_out : for i in 0 to 3 generate
    fout(i) <= out_v(i) when out_oe(i) = '1' else 'Z';
  end generate;

  g_io : for i in 0 to 3 generate
    spi_io(i) <= io_out(i) when io_oe(i) = '1' else 'Z';
  end generate;
  io_in <= spi_io;

  irq <= irq_i;
  led <= irq_i & locked;
end architecture;
