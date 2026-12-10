-- Clock unit placeholder (proposal: on-chip PLL with bypass).
-- BYPASS = '1': the core runs directly from the external clock (200 MHz LVDS,
-- today's decided scheme). BYPASS = '0': a PLL would multiply a 10-40 MHz
-- reference to the core clock (400 MHz proposal). The PLL is licensed IP or a
-- separate design; this RTL model passes the clock through in both modes so
-- the rest of the chip can be simulated. LOCKED is always '1' here.
library ieee;
use ieee.std_logic_1164.all;

entity fm_clock_unit is
  port (
    ref_clk : in  std_logic;
    bypass  : in  std_logic;
    clk_out : out std_logic;
    locked  : out std_logic
  );
end entity;

architecture placeholder of fm_clock_unit is
begin
  clk_out <= ref_clk;   -- replace with PLL macro instance (bypass mux inside the macro wrapper)
  locked  <= '1';
end architecture;
