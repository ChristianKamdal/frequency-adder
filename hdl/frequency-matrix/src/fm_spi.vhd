-- SPI slave (mode 0) with single or quad data lines, oversampled in the core
-- clock domain (SCLK <= f_core / 16 recommended in this RTL).
-- Transactions (CS_N low):
--   0x02 WRITE : cmd, 24-bit word address, then 32-bit words (auto-increment)
--   0x03 READ  : cmd, 24-bit word address, 8 dummy bits, then 32-bit words
--   0x10 COMMIT, 0x11 COPY active->shadow, 0x20 SYNC NOW, 0x30 CLEAR STATUS
--   0x40 QUAD ON, 0x41 QUAD OFF (affects following transactions)
-- Single mode: MOSI = IO0, MISO = IO1. Quad mode: IO3..IO0, MSB nibble first.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;

entity fm_spi is
  port (
    clk, rst  : in  std_logic;
    sclk      : in  std_logic;
    cs_n      : in  std_logic;
    io_in     : in  std_logic_vector(3 downto 0);
    io_out    : out std_logic_vector(3 downto 0);
    io_oe     : out std_logic_vector(3 downto 0);
    wr_stb    : out std_logic;
    wr_addr   : out unsigned(23 downto 0);
    wr_data   : out word_t;
    rd_stb    : out std_logic;
    rd_addr   : out unsigned(23 downto 0);
    rd_data   : in  word_t;
    cmd_stb   : out std_logic;
    cmd_code  : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of fm_spi is
begin
  process (clk)
    type st_t is (S_CMD, S_ADDR, S_WDATA, S_DUMMY, S_RDATA, S_IGNORE);
    variable st    : st_t := S_CMD;
    variable quad  : std_logic := '0';
    variable sc1, sc2, sc3, cs1, cs2 : std_logic := '1';
    variable io1, io2 : std_logic_vector(3 downto 0) := (others => '0');
    variable sr    : std_logic_vector(31 downto 0) := (others => '0');
    variable osr   : std_logic_vector(31 downto 0) := (others => '0');
    variable cnt, ocnt, w : natural := 0;
    variable cmd   : std_logic_vector(7 downto 0) := (others => '0');
    variable addr, raddr : unsigned(23 downto 0) := (others => '0');
  begin
    if rising_edge(clk) then
      wr_stb <= '0'; rd_stb <= '0'; cmd_stb <= '0';
      if rst = '1' then
        st := S_CMD; quad := '0'; cnt := 0; io_oe <= (others => '0'); io_out <= (others => '0');
        sc1 := '0'; sc2 := '0'; sc3 := '0'; cs1 := '1'; cs2 := '1';
      else
        sc3 := sc2; sc2 := sc1; sc1 := sclk;
        cs2 := cs1; cs1 := cs_n;
        io2 := io1; io1 := io_in;
        if quad = '1' then w := 4; else w := 1; end if;
        if cs2 = '1' then
          st := S_CMD; cnt := 0; io_oe <= (others => '0');
        else
          if sc2 = '1' and sc3 = '0' then                    -- rising SCLK: sample
            if w = 4 then sr := sr(27 downto 0) & io2;
            else sr := sr(30 downto 0) & io2(0); end if;
            cnt := cnt + w;
            case st is
              when S_CMD =>
                if cnt = 8 then
                  cmd := sr(7 downto 0); cnt := 0;
                  case cmd is
                    when x"02" | x"03" => st := S_ADDR;
                    when x"40" => quad := '1'; st := S_IGNORE;
                    when x"41" => quad := '0'; st := S_IGNORE;
                    when others => cmd_stb <= '1'; cmd_code <= cmd; st := S_IGNORE;
                  end case;
                end if;
              when S_ADDR =>
                if cnt = 24 then
                  addr := unsigned(sr(23 downto 0)); cnt := 0;
                  if cmd = x"02" then st := S_WDATA;
                  else
                    st := S_DUMMY; rd_stb <= '1'; rd_addr <= addr; raddr := addr;
                  end if;
                end if;
              when S_WDATA =>
                if cnt = 32 then
                  wr_stb <= '1'; wr_addr <= addr; wr_data <= sr; addr := addr + 1; cnt := 0;
                end if;
              when S_DUMMY =>
                if cnt = 8 then
                  osr := rd_data; ocnt := 0; cnt := 0;
                  raddr := raddr + 1; rd_stb <= '1'; rd_addr <= raddr;   -- prefetch next word
                  st := S_RDATA;
                end if;
              when others => null;
            end case;
          elsif sc2 = '0' and sc3 = '1' and st = S_RDATA then   -- falling SCLK: drive
            if ocnt = 32 then
              osr := rd_data; ocnt := 0;
              raddr := raddr + 1; rd_stb <= '1'; rd_addr <= raddr;
            end if;
            if w = 4 then
              io_out <= osr(31 downto 28); io_oe <= "1111";
              osr := osr(27 downto 0) & "0000";
            else
              io_out(1) <= osr(31); io_oe <= "0010";
              osr := osr(30 downto 0) & '0';
            end if;
            ocnt := ocnt + w;
          end if;
        end if;
      end if;
    end if;
  end process;
end architecture;
