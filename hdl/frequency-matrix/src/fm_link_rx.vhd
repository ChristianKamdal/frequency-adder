-- Value link receiver: oversampled in the core clock domain (all chips share
-- one clock reference). 2-FF synchronisers on clock and data, sample data on
-- the rising LCLK edge, 40 bit-times per 80-bit packet; a gap of more than 8
-- clocks without an LCLK edge resets the frame. Packet is held until acked.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;

entity fm_link_rx is
  port (
    clk, rst      : in  std_logic;
    lclk, ld0, ld1: in  std_logic;
    pkt_out       : out std_logic_vector(PKT_W-1 downto 0);
    valid         : out std_logic;
    ack           : in  std_logic;
    ovf           : out std_logic
  );
end entity;

architecture rtl of fm_link_rx is
begin
  process (clk)
    variable c1, c2, c3, a1, a2, b1, b2 : std_logic := '0';
    variable sr    : std_logic_vector(PKT_W-1 downto 0) := (others => '0');
    variable cnt   : natural := 0;
    variable idle  : natural := 0;
    variable v     : std_logic := '0';
  begin
    if rising_edge(clk) then
      ovf <= '0';
      if rst = '1' then
        cnt := 0; idle := 0; v := '0'; c1 := '0'; c2 := '0'; c3 := '0';
      else
        if ack = '1' then v := '0'; end if;
        c3 := c2; c2 := c1; c1 := lclk;
        a2 := a1; a1 := ld0;
        b2 := b1; b1 := ld1;
        if c2 = '1' and c3 = '0' then
          sr := sr(PKT_W-3 downto 0) & a2 & b2;
          cnt := cnt + 1; idle := 0;
          if cnt = PKT_W/2 then
            if v = '1' then ovf <= '1'; end if;          -- previous packet not taken: dropped
            pkt_out <= sr; v := '1'; cnt := 0;
          end if;
        else
          if idle > 8 then cnt := 0; else idle := idle + 1; end if;
        end if;
      end if;
      valid <= v;
    end if;
  end process;
end architecture;
