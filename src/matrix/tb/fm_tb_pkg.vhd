-- Testbench helpers: SPI master procedures, frequency -> 48-bit step, list words.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use work.fm_pkg.all;

package fm_tb_pkg is
  constant TCLK : time := 5 ns;            -- 200 MHz core clock
  constant TH   : time := 40 ns;           -- SPI half period (SCLK = 12.5 MHz)
  constant F_CLK : real := 200.0e6;

  -- register map (subset, word addresses)
  constant R_STATUS  : natural := 16#000002#;
  constant R_CHIP    : natural := 16#000003#;
  constant R_TIMEOUT : natural := 16#000004#;
  constant R_KSHIFT  : natural := 16#000005#;
  constant R_MODE    : natural := 16#000006#;
  constant R_GATE    : natural := 16#000008#;
  constant R_C       : natural := 16#000010#;
  constant R_INCFG   : natural := 16#000100#;
  constant R_OUTCFG  : natural := 16#000200#;
  constant R_NLEV    : natural := 16#001000#;
  constant R_LEVEND  : natural := 16#001001#;
  constant R_SCHED   : natural := 16#002000#;
  constant R_EXP     : natural := 16#200000#;
  constant R_EXPM    : natural := 16#210000#;
  constant R_ROUTE   : natural := 16#300000#;
  constant R_LIST    : natural := 16#400000#;
  constant R_VLO     : natural := 16#800000#;
  constant R_VHI     : natural := 16#900000#;

  function w32(n : natural) return word_t;
  -- step = round(f * 2^48 / f_clk) (as written over SPI) or floor (as measured)
  function hz_to_step(f : real; do_round : boolean := true) return val_t;
  function step_to_hz(v : val_t) return real;
  function hdr(len : natural; addsub_src : natural) return word_t;

  procedure spi_xfer(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     bits_in : in std_logic_vector; bits_out : out std_logic_vector);
  procedure spi_write(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                      addr : natural; words : word_array);
  procedure spi_write1(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                       addr : natural; word : word_t);
  procedure spi_read(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     addr : natural; words : out word_array);
  procedure spi_cmd(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                    code : std_logic_vector(7 downto 0));
  procedure read_value(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                       src : natural; v : out val_t);
  procedure write_c(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                    c_index : natural; v : val_t);
  procedure write_fa(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     fa : natural; addsub_src : natural; srcs : nat_array);
end package;

package body fm_tb_pkg is
  function w32(n : natural) return word_t is
  begin
    return std_logic_vector(to_unsigned(n, 32));
  end function;

  function hz_to_step(f : real; do_round : boolean := true) return val_t is
    variable x  : real := f * 2.0**48 / F_CLK;
    variable hi, lo : real;
  begin
    if do_round then x := round(x); else x := floor(x); end if;
    hi := floor(x / 2.0**24);
    lo := x - hi * 2.0**24;
    return to_unsigned(integer(hi), 24) & to_unsigned(integer(lo), 24);
  end function;

  function step_to_hz(v : val_t) return real is
  begin
    return (real(to_integer(v(47 downto 24))) * 2.0**24 + real(to_integer(v(23 downto 0))))
           * F_CLK / 2.0**48;
  end function;

  function hdr(len : natural; addsub_src : natural) return word_t is
    variable w : word_t := (others => '0');
  begin
    w(5 downto 0)   := std_logic_vector(to_unsigned(len, 6));
    w(31 downto 16) := std_logic_vector(to_unsigned(addsub_src, 16));
    return w;
  end function;

  procedure spi_xfer(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     bits_in : in std_logic_vector; bits_out : out std_logic_vector) is
    variable o : std_logic_vector(bits_in'length-1 downto 0);
    alias bi : std_logic_vector(bits_in'length-1 downto 0) is bits_in;
  begin
    for i in bi'length-1 downto 0 loop
      mosi <= bi(i);
      wait for TH;
      sclk <= '1';
      o(i) := miso;
      wait for TH;
      sclk <= '0';
    end loop;
    bits_out := o;
  end procedure;

  procedure spi_write(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                      addr : natural; words : word_array) is
    variable dummy : std_logic_vector(31 downto 0);
    variable d8 : std_logic_vector(7 downto 0);
    variable d24 : std_logic_vector(23 downto 0);
  begin
    cs_n <= '0'; wait for TH;
    spi_xfer(sclk, cs_n, mosi, miso, x"02", d8);
    spi_xfer(sclk, cs_n, mosi, miso, std_logic_vector(to_unsigned(addr, 24)), d24);
    for i in words'range loop
      spi_xfer(sclk, cs_n, mosi, miso, words(i), dummy);
    end loop;
    wait for TH; cs_n <= '1'; wait for 4 * TH;
  end procedure;

  procedure spi_write1(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                       addr : natural; word : word_t) is
    variable ws : word_array(0 to 0);
  begin
    ws(0) := word;
    spi_write(sclk, cs_n, mosi, miso, addr, ws);
  end procedure;

  procedure spi_read(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     addr : natural; words : out word_array) is
    variable d8 : std_logic_vector(7 downto 0);
    variable d24 : std_logic_vector(23 downto 0);
    variable d32 : std_logic_vector(31 downto 0);
  begin
    cs_n <= '0'; wait for TH;
    spi_xfer(sclk, cs_n, mosi, miso, x"03", d8);
    spi_xfer(sclk, cs_n, mosi, miso, std_logic_vector(to_unsigned(addr, 24)), d24);
    spi_xfer(sclk, cs_n, mosi, miso, x"00", d8);                -- dummy byte
    for i in words'range loop
      spi_xfer(sclk, cs_n, mosi, miso, x"00000000", d32);
      words(i) := d32;
    end loop;
    wait for TH; cs_n <= '1'; wait for 4 * TH;
  end procedure;

  procedure spi_cmd(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                    code : std_logic_vector(7 downto 0)) is
    variable d8 : std_logic_vector(7 downto 0);
  begin
    cs_n <= '0'; wait for TH;
    spi_xfer(sclk, cs_n, mosi, miso, code, d8);
    wait for TH; cs_n <= '1'; wait for 4 * TH;
  end procedure;

  procedure read_value(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                       src : natural; v : out val_t) is
    variable lo, hi : word_array(0 to 0);
  begin
    spi_read(sclk, cs_n, mosi, miso, R_VLO + src, lo);
    spi_read(sclk, cs_n, mosi, miso, R_VHI + src, hi);
    v := unsigned(hi(0)(15 downto 0)) & unsigned(lo(0));
  end procedure;

  procedure write_c(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                    c_index : natural; v : val_t) is
    variable ws : word_array(0 to 1);
  begin
    ws(0) := std_logic_vector(v(31 downto 0));
    ws(1) := x"0000" & std_logic_vector(v(47 downto 32));
    spi_write(sclk, cs_n, mosi, miso, R_C + 2 * (c_index - 1), ws);
  end procedure;

  procedure write_fa(signal sclk, cs_n, mosi : out std_logic; signal miso : in std_logic;
                     fa : natural; addsub_src : natural; srcs : nat_array) is
    variable ws : word_array(0 to srcs'length);
    variable j  : natural := 1;
  begin
    ws(0) := hdr(srcs'length, addsub_src);
    for i in srcs'range loop
      ws(j) := w32(srcs(i)); j := j + 1;
    end loop;
    spi_write(sclk, cs_n, mosi, miso, R_LIST + fa * LIST_LEN, ws);
  end procedure;
end package body;
