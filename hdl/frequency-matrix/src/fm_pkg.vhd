-- Frequency matrix chip: shared types, constants and source address map.
-- VHDL-2008.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package fm_pkg is
  constant VAL_W    : natural := 48;                 -- frequency value width (NCO step units)
  constant ADDR_W   : natural := 16;                 -- source address width
  constant LIST_LEN : natural := 64;                 -- words per FA list: header + 63 entries
  constant PKT_W    : natural := 80;                 -- link packet width

  subtype val_t  is unsigned(VAL_W-1 downto 0);
  subtype addr_t is unsigned(ADDR_W-1 downto 0);
  subtype word_t is std_logic_vector(31 downto 0);

  type val_array  is array (natural range <>) of val_t;
  type addr_array is array (natural range <>) of addr_t;
  type word_array is array (natural range <>) of word_t;
  type u32_array  is array (natural range <>) of unsigned(31 downto 0);
  type nat_array  is array (natural range <>) of natural;

  -- Source address map (fixed part):
  --   0 = constant low, 1 = constant high, 2..9 = C1..C8,
  --   IN_BASE .. IN_BASE+N_IN-1          = external inputs
  --   IMP_BASE .. IMP_BASE+N_IMP-1       = import slots (value link)
  --   FA_BASE .. FA_BASE+M-1             = frequency adder results
  constant SRC_CONST_LO : natural := 0;
  constant SRC_CONST_HI : natural := 1;
  constant SRC_C_BASE   : natural := 2;
  constant N_CONST_F    : natural := 8;
  constant IN_BASE      : natural := 16;

  -- Packet layout: [79:70] source chip, [69:54] global value id, [53:6] value, [5:0] control
  function make_pkt(chip : unsigned(9 downto 0); gid : unsigned(15 downto 0); v : val_t)
    return std_logic_vector;

  -- Full scale K = floor(2^48 / FULL_SCALE_DIV)
  function full_scale(div : positive) return val_t;

  function clog2(n : positive) return natural;
end package;

package body fm_pkg is
  function make_pkt(chip : unsigned(9 downto 0); gid : unsigned(15 downto 0); v : val_t)
    return std_logic_vector is
    variable p : std_logic_vector(PKT_W-1 downto 0);
  begin
    p(79 downto 70) := std_logic_vector(chip);
    p(69 downto 54) := std_logic_vector(gid);
    p(53 downto 6)  := std_logic_vector(v);
    p(5 downto 0)   := "000001";
    return p;
  end function;

  function full_scale(div : positive) return val_t is
    variable one : unsigned(VAL_W downto 0) := (others => '0');
  begin
    one(VAL_W) := '1';
    return resize(one / to_unsigned(div, VAL_W + 1), VAL_W);
  end function;

  function clog2(n : positive) return natural is
    variable r : natural := 0;
    variable v : natural := 1;
  begin
    while v < n loop
      v := v * 2; r := r + 1;
    end loop;
    return r;
  end function;
end package body;
