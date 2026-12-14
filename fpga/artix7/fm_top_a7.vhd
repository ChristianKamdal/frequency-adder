-- Frequency matrix on the Artix-7 35T test board (fpga/artix7).
--
-- Clocking: the board has no fast oscillator. A 20 MHz TCXO (+-2.5 ppm) and an optional external
-- reference on the SMA (default 10 MHz) each feed their own MMCM, which multiplies to the VCO
-- (600-1200 MHz) and divides down to the core clock. The MMCM keeps the reference's accuracy exactly
-- (the output is reference x M / D), so the TCXO sets the ppm of every frequency the matrix measures.
-- DIP0 selects the reference (on = external); the switch-over is glitch-free (BUFGMUX_CTRL) and only
-- happens when the external MMCM is locked. Select the reference before reset: if the external
-- reference disappears while selected, the core clock stops until it returns or the board is reset.
--
-- Core clock: CORE_HZ (20 MHz as on the ECP5 prototype, so the step formula is unchanged:
-- step = round(f * 2^48 / CORE_HZ)). Raise it once Vivado timing shows margin; change the MMCM
-- divider constants below and FULL_SCALE_DIV = CORE_HZ / 2 MHz together.
--
-- Board inputs pass through 74LVC14 Schmitt inverters, so fin_n is inverted here.
-- The board has one output enable for all 16 drivers (two 74LVC245): it is enabled when any output
-- of the matrix is enabled; outputs that are not enabled drive '0'.
library ieee;
use ieee.std_logic_1164.all;
library unisim;
use unisim.vcomponents.all;

entity fm_top_a7 is
  generic (
    N_IN   : natural := 8;    -- inputs used (board has 64). 35T: 8; a 100T in the same footprint: up to 64
    N_OUT  : natural := 4;    -- outputs used (board has 16)
    M_FA   : natural := 32;   -- FAs
    B_ENG  : natural := 2;    -- engines
    -- MMCM settings, VCO = f_in * MULT, core = VCO / DIV  (VCO 600-1200 MHz for speed grade -1)
    TCXO_MULT : real := 40.0;  TCXO_DIV : real := 40.0;   -- 20 MHz * 40 = 800 MHz / 40 = 20 MHz
    EXT_REF_NS : real := 100.0;                           -- external reference period (10 MHz)
    EXT_MULT  : real := 60.0;  EXT_DIV  : real := 30.0;   -- 10 MHz * 60 = 600 MHz / 30 = 20 MHz
    FULL_SCALE_DIV : natural := 10                        -- CORE_HZ / 2 MHz
  );
  port (
    clk_tcxo   : in    std_logic;                      -- 20 MHz TCXO (MRCC)
    clk_ext    : in    std_logic;                      -- external reference, squared by a 74LVC1G17 (MRCC)
    btn_rst_n  : in    std_logic;                      -- RESET button
    host_rst_n : in    std_logic;                      -- reset from the USB host (FT2232H BDBUS7), pulled up
    dip        : in    std_logic_vector(3 downto 0);   -- DIP0 = reference select (low = switch on = external)
    fin_n      : in    std_logic_vector(63 downto 0);  -- frequency inputs, inverted by the input buffers
    fout       : out   std_logic_vector(15 downto 0);  -- to the 74LVC245 drivers
    fout_oe_n  : out   std_logic;                      -- driver enable, low = on (pulled up on the board)
    spi_sclk   : in    std_logic;
    spi_cs_n   : in    std_logic;
    spi_io     : inout std_logic_vector(3 downto 0);   -- IO0 = MOSI, IO1 = MISO in single mode
    update     : in    std_logic;
    sync       : in    std_logic;
    irq        : out   std_logic;
    led        : out   std_logic_vector(5 downto 0)    -- 0 MMCM locked, 1 IRQ, 2 ext ref in use, 3-5 off
  );
end entity;

architecture rtl of fm_top_a7 is
  signal fb_t, fb_t_buf, clk_t, lock_t : std_logic;
  signal fb_e, fb_e_buf, clk_e, lock_e : std_logic;
  signal clk, sel_ext, sel_ext_s, locked, rst_n, irq_i : std_logic;
  signal sel_meta : std_logic_vector(1 downto 0) := "00";
  signal in_v : std_logic_vector(N_IN - 1 downto 0);
  signal out_v, out_oe : std_logic_vector(N_OUT - 1 downto 0);
  signal io_in, io_out, io_oe : std_logic_vector(3 downto 0);
begin
  -- ---- clocking ----------------------------------------------------------------------------------
  u_mmcm_tcxo : MMCME2_BASE
    generic map (CLKIN1_PERIOD => 50.0, CLKFBOUT_MULT_F => TCXO_MULT, DIVCLK_DIVIDE => 1,
                 CLKOUT0_DIVIDE_F => TCXO_DIV, BANDWIDTH => "OPTIMIZED")
    port map (CLKIN1 => clk_tcxo, CLKFBIN => fb_t_buf, CLKFBOUT => fb_t, CLKOUT0 => clk_t,
              LOCKED => lock_t, PWRDWN => '0', RST => '0',
              CLKFBOUTB => open, CLKOUT0B => open, CLKOUT1 => open, CLKOUT1B => open, CLKOUT2 => open,
              CLKOUT2B => open, CLKOUT3 => open, CLKOUT3B => open, CLKOUT4 => open, CLKOUT5 => open,
              CLKOUT6 => open);
  u_fb_t : BUFG port map (I => fb_t, O => fb_t_buf);

  u_mmcm_ext : MMCME2_BASE
    generic map (CLKIN1_PERIOD => EXT_REF_NS, CLKFBOUT_MULT_F => EXT_MULT, DIVCLK_DIVIDE => 1,
                 CLKOUT0_DIVIDE_F => EXT_DIV, BANDWIDTH => "OPTIMIZED")
    port map (CLKIN1 => clk_ext, CLKFBIN => fb_e_buf, CLKFBOUT => fb_e, CLKOUT0 => clk_e,
              LOCKED => lock_e, PWRDWN => '0', RST => '0',
              CLKFBOUTB => open, CLKOUT0B => open, CLKOUT1 => open, CLKOUT1B => open, CLKOUT2 => open,
              CLKOUT2B => open, CLKOUT3 => open, CLKOUT3B => open, CLKOUT4 => open, CLKOUT5 => open,
              CLKOUT6 => open);
  u_fb_e : BUFG port map (I => fb_e, O => fb_e_buf);

  -- reference select: DIP0 on (low) and external MMCM locked. Synchronised to the running core clock.
  sel_ext <= (not dip(0)) and lock_e;
  process (clk) begin
    if rising_edge(clk) then
      sel_meta <= sel_meta(0) & sel_ext;
    end if;
  end process;
  sel_ext_s <= sel_meta(1);

  u_clkmux : BUFGMUX_CTRL port map (I0 => clk_t, I1 => clk_e, S => sel_ext_s, O => clk);

  locked <= lock_t and (lock_e or not sel_ext_s);
  rst_n  <= btn_rst_n and host_rst_n and locked;

  -- ---- frequency matrix --------------------------------------------------------------------------
  in_v <= not fin_n(N_IN - 1 downto 0);

  u_chip : entity work.fm_chip
    generic map (
      N_IN => N_IN, N_OUT => N_OUT, M => M_FA, B => B_ENG, N_IMP => 4, N_EXP => 4, N_ROUTE => 16, N_LEV => 16,
      N_TX => 1, N_RX => 1, FULL_SCALE_DIV => FULL_SCALE_DIV, DIV_STEPS => 1)
    port map (
      clk_ref => clk, pll_bypass => '1', rst_n => rst_n,
      in_pins => in_v, out_pins => out_v, out_oe => out_oe,
      spi_sclk => spi_sclk, spi_cs_n => spi_cs_n,
      spi_io_in => io_in, spi_io_out => io_out, spi_io_oe => io_oe,
      update_pin => update, sync_pin => sync, boot_pin => '0', irq => irq_i);

  g_out : for i in 0 to 15 generate
    g_used : if i < N_OUT generate
      fout(i) <= out_v(i) and out_oe(i);
    end generate;
    g_free : if i >= N_OUT generate
      fout(i) <= '0';
    end generate;
  end generate;
  fout_oe_n <= '0' when out_oe /= (out_oe'range => '0') else '1';

  g_io : for i in 0 to 3 generate
    spi_io(i) <= io_out(i) when io_oe(i) = '1' else 'Z';
  end generate;
  io_in <= spi_io;

  irq <= irq_i;
  led <= "000" & sel_ext_s & irq_i & locked;
end architecture;
