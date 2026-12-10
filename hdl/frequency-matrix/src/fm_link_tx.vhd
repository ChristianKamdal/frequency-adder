-- Value link transmitter: 80-bit packets over clock + 2 data lanes.
-- Bit period = 4 core clocks (data changes with LCLK low, LCLK rises mid-bit).
-- Gap of >= 12 clocks between packets (frame boundary for the receiver).
-- Small packet FIFO. VHDL-2008.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;

entity fm_link_tx is
  generic (DEPTH : positive := 4);
  port (
    clk, rst : in  std_logic;
    push     : in  std_logic;
    pkt_in   : in  std_logic_vector(PKT_W-1 downto 0);
    full     : out std_logic;
    lclk, ld0, ld1 : out std_logic
  );
end entity;

architecture rtl of fm_link_tx is
  type fifo_t is array (0 to DEPTH-1) of std_logic_vector(PKT_W-1 downto 0);
begin
  process (clk)
    variable fifo  : fifo_t;
    variable cnt, rd, wr : natural := 0;
    variable sending : boolean := false;
    variable sr    : std_logic_vector(PKT_W-1 downto 0);
    variable bitn  : natural := 0;   -- 0..39
    variable ph    : natural := 0;   -- 0..3
    variable gap   : natural := 0;
  begin
    if rising_edge(clk) then
      if rst = '1' then
        cnt := 0; rd := 0; wr := 0; sending := false; gap := 0;
        lclk <= '0'; ld0 <= '0'; ld1 <= '0';
      else
        if push = '1' and cnt < DEPTH then
          for i in 0 to DEPTH-1 loop                 -- static index: a register FIFO, not a RAM
            if i = wr then fifo(i) := pkt_in; end if;
          end loop;
          wr := (wr + 1) mod DEPTH; cnt := cnt + 1;
        end if;
        if not sending then
          lclk <= '0';
          if gap > 0 then
            gap := gap - 1;
          elsif cnt > 0 then
            sr := fifo(rd); rd := (rd + 1) mod DEPTH; cnt := cnt - 1;
            sending := true; bitn := 0; ph := 0;
          end if;
        end if;
        if sending then
          case ph is
            when 0 =>
              lclk <= '0';
              ld0 <= sr(PKT_W-1); ld1 <= sr(PKT_W-2);
            when 2 =>
              lclk <= '1';
            when 3 =>
              sr := sr(PKT_W-3 downto 0) & "00";
              if bitn = PKT_W/2 - 1 then
                sending := false; gap := 12;
              else
                bitn := bitn + 1;
              end if;
            when others => null;
          end case;
          ph := (ph + 1) mod 4;
        end if;
        if cnt >= DEPTH - 1 then full <= '1'; else full <= '0'; end if;
      end if;
    end if;
  end process;
end architecture;
