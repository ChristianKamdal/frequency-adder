-- Frequency matrix chip: top level (pins).
-- 64 signal inputs, 16 signal outputs (dual-use as link ports), CLK / reference,
-- PLL bypass strap, RST_N, Quad SPI, UPDATE, SYNC, IRQ, BOOT (reserved).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;

entity fm_chip is
  generic (
    N_IN           : positive := 64;
    N_OUT          : positive := 16;
    M              : positive := 20000;
    B              : positive := 13;
    N_IMP          : positive := 1024;
    N_EXP          : positive := 256;
    N_ROUTE        : positive := 16384;
    N_LEV          : positive := 1024;
    N_TX           : natural  := 5;
    N_RX           : natural  := 8;
    TS_W           : positive := 32;
    FULL_SCALE_DIV : positive := 100;
    DIV_STEPS      : positive := 4
  );
  port (
    clk_ref    : in  std_logic;                      -- CLK pin (LVDS receiver output) or PLL reference
    pll_bypass : in  std_logic;                      -- strap
    rst_n      : in  std_logic;
    in_pins    : in  std_logic_vector(N_IN-1 downto 0);
    out_pins   : out std_logic_vector(N_OUT-1 downto 0);
    out_oe     : out std_logic_vector(N_OUT-1 downto 0);  -- '0' = high-Z
    spi_sclk   : in  std_logic;
    spi_cs_n   : in  std_logic;
    spi_io_in  : in  std_logic_vector(3 downto 0);
    spi_io_out : out std_logic_vector(3 downto 0);
    spi_io_oe  : out std_logic_vector(3 downto 0);
    update_pin : in  std_logic;
    sync_pin   : in  std_logic;
    boot_pin   : in  std_logic;                      -- reserved (boot from SPI flash not implemented)
    irq        : out std_logic
  );
end entity;

architecture rtl of fm_chip is
  signal clk, locked : std_logic;
  signal rst_s       : std_logic_vector(1 downto 0) := (others => '1');
  signal rst         : std_logic;
  signal wr_stb, rd_stb, cmd_stb : std_logic;
  signal wr_addr, rd_addr : unsigned(23 downto 0);
  signal wr_data, rd_data : word_t;
  signal cmd_code : std_logic_vector(7 downto 0);
begin
  u_clk : entity work.fm_clock_unit
    port map (ref_clk => clk_ref, bypass => pll_bypass, clk_out => clk, locked => locked);

  -- reset synchroniser (also held while the PLL is not locked)
  process (clk, rst_n)
  begin
    if rst_n = '0' then
      rst_s <= (others => '1');
    elsif rising_edge(clk) then
      rst_s <= rst_s(0) & not locked;
    end if;
  end process;
  rst <= rst_s(1);

  u_spi : entity work.fm_spi
    port map (clk => clk, rst => rst, sclk => spi_sclk, cs_n => spi_cs_n,
              io_in => spi_io_in, io_out => spi_io_out, io_oe => spi_io_oe,
              wr_stb => wr_stb, wr_addr => wr_addr, wr_data => wr_data,
              rd_stb => rd_stb, rd_addr => rd_addr, rd_data => rd_data,
              cmd_stb => cmd_stb, cmd_code => cmd_code);

  u_core : entity work.fm_core
    generic map (N_IN => N_IN, N_OUT => N_OUT, M => M, B => B, N_IMP => N_IMP, N_EXP => N_EXP,
                 N_ROUTE => N_ROUTE, N_LEV => N_LEV, N_TX => N_TX, N_RX => N_RX, TS_W => TS_W,
                 FULL_SCALE_DIV => FULL_SCALE_DIV, DIV_STEPS => DIV_STEPS)
    port map (clk => clk, rst => rst, in_pins => in_pins, out_pins => out_pins, out_oe => out_oe,
              sync_pin => sync_pin, update_pin => update_pin, irq => irq,
              wr_stb => wr_stb, wr_addr => wr_addr, wr_data => wr_data,
              rd_stb => rd_stb, rd_addr => rd_addr, rd_data => rd_data,
              cmd_stb => cmd_stb, cmd_code => cmd_code);
end architecture;
