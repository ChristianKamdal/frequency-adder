-- Simple dual-port RAM: one write port, one read port with a clocked read.
-- Written in the style that FPGA tools map to block RAM (Xilinx BRAM, Intel M9K/M10K/M20K,
-- Lattice EBR) and that maps to an SRAM macro wrapper in silicon. Read-during-write to the
-- same address returns the old data. No reset (block RAM contents cannot be reset).
library ieee;
use ieee.std_logic_1164.all;

entity fm_ram is
  generic (W : positive; D : positive);
  port (
    clk : in  std_logic;
    we  : in  std_logic;
    wa  : in  natural range 0 to D-1;
    wd  : in  std_logic_vector(W-1 downto 0);
    ra  : in  natural range 0 to D-1;
    rq  : out std_logic_vector(W-1 downto 0)
  );
end entity;

architecture rtl of fm_ram is
  type mem_t is array (0 to D-1) of std_logic_vector(W-1 downto 0);
  signal mem : mem_t := (others => (others => '0'));
begin
  process (clk)
  begin
    if rising_edge(clk) then
      if we = '1' then
        mem(wa) <= wd;
      end if;
      rq <= mem(ra);
    end if;
  end process;
end architecture;
