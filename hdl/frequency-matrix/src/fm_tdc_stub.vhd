-- TDC placeholder (proposal: time-to-digital converter in each input front end).
-- A delay line (~100 taps of ~50 ps) would time the first and last edge of each
-- measurement and add FINE_BITS fractional bits to the timestamps. Not used by
-- the current RTL (FINE_BITS = 0 behaviour); kept as the hook for that proposal.
library ieee;
use ieee.std_logic_1164.all;

entity fm_tdc_stub is
  generic (FINE_BITS : natural := 7);
  port (
    clk     : in  std_logic;
    edge_in : in  std_logic;
    fine    : out std_logic_vector(FINE_BITS-1 downto 0)
  );
end entity;

architecture placeholder of fm_tdc_stub is
begin
  fine <= (others => '0');
end architecture;
