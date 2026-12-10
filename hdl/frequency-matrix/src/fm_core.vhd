-- Frequency matrix chip: core.
--
-- Contains the configuration register file (two banks: active and shadow),
-- the 64 input front ends with a shared divider, the value store, the sum
-- engines with dependency-level scheduling, the output stage (NCO / raw
-- pass-through / constants), SYNC, and the value-link core (export scan,
-- forwarding, imports). SPI decoding and link serialisers are separate
-- entities. One clock domain (core clock). VHDL-2008.
--
-- Memory structure (block-RAM version, 2026-12-10). All large memories are
-- simple dual-port RAMs (fm_ram: one write port, one clocked read port), which
-- FPGA tools map to block RAM and silicon to SRAM macros:
--   * list RAM, split in a header RAM (length + ADD/SUB source, 22 bits per FA)
--     and an entry RAM (16-bit source address per entry); one copy per engine
--     plus one auxiliary copy (SPI readback, copy command). Writes go to all copies.
--   * value RAM for imports and FA results; one copy per engine plus one auxiliary
--     copy (SPI readback, export scan, output NCO refresh). A single writer
--     (engine results, link imports) writes all copies.
--   * schedule, level ends, routing table, export tables, export "last value".
-- Small configuration (C1-C8, input / output / gate settings, mode) and the 64
-- measured input values stay in registers.
-- Engines are pipelined: one list entry per clock after a short start-up.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.fm_pkg.all;

entity fm_core is
  generic (
    N_IN           : positive := 64;
    N_OUT          : positive := 16;
    M              : positive := 20000;  -- number of frequency adders (FAs)
    B              : positive := 13;     -- number of sum engines
    N_IMP          : positive := 1024;   -- import slots (value link)
    N_EXP          : positive := 256;    -- export table entries
    N_ROUTE        : positive := 16384;  -- routing table entries (global ids 0..N_ROUTE-1)
    N_LEV          : positive := 1024;   -- max dependency levels
    N_TX           : natural  := 5;      -- link TX ports (on output pins)
    N_RX           : natural  := 8;      -- link RX ports (on input pins)
    TS_W           : positive := 32;     -- timestamp width
    FULL_SCALE_DIV : positive := 100;    -- K = 2^48 / FULL_SCALE_DIV
    DIV_STEPS      : positive := 4       -- divider quotient bits per clock
  );
  port (
    clk        : in  std_logic;
    rst        : in  std_logic;
    -- pins (after pads)
    in_pins    : in  std_logic_vector(N_IN-1 downto 0);
    out_pins   : out std_logic_vector(N_OUT-1 downto 0);
    out_oe     : out std_logic_vector(N_OUT-1 downto 0);
    sync_pin   : in  std_logic;
    update_pin : in  std_logic;
    irq        : out std_logic;
    -- register interface from SPI
    wr_stb     : in  std_logic;
    wr_addr    : in  unsigned(23 downto 0);
    wr_data    : in  word_t;
    rd_stb     : in  std_logic;
    rd_addr    : in  unsigned(23 downto 0);
    rd_data    : out word_t;
    cmd_stb    : in  std_logic;
    cmd_code   : in  std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of fm_core is
  constant IMP_BASE : natural := IN_BASE + N_IN;
  constant FA_BASE  : natural := IMP_BASE + N_IMP;
  constant N_SRC    : natural := FA_BASE + M;
  constant N_DYN    : natural := N_IMP + M;          -- value RAM: imports, then FAs
  constant K_FS     : val_t   := full_scale(FULL_SCALE_DIV);
  constant LISTSZ   : natural := M * LIST_LEN;
  constant HDR_W    : natural := 22;                 -- ADD/SUB source (16) & length (6)
  constant ENT_W    : natural := 16;
  constant NCP      : natural := B + 1;              -- RAM copies: one per engine + auxiliary
  constant AUX      : natural := B;
  constant COPY_N   : natural := maximum(maximum(LISTSZ, N_ROUTE), maximum(N_LEV, 2));

  -- register map (word addresses)
  constant A_ID      : natural := 16#000000#;
  constant A_STATUS  : natural := 16#000002#;
  constant A_CHIP    : natural := 16#000003#;
  constant A_TIMEOUT : natural := 16#000004#;
  constant A_KSHIFT  : natural := 16#000005#;
  constant A_MODE    : natural := 16#000006#;
  constant A_IRQMASK : natural := 16#000007#;
  constant A_GATE    : natural := 16#000008#;  -- 4 words
  constant A_C       : natural := 16#000010#;  -- 16 words (lo, hi per C)
  constant A_INCFG   : natural := 16#000100#;
  constant A_OUTCFG  : natural := 16#000200#;
  constant A_NLEV    : natural := 16#001000#;
  constant A_LEVEND  : natural := 16#001001#;
  constant A_SCHED   : natural := 16#002000#;
  constant A_EXP     : natural := 16#200000#;
  constant A_EXPM    : natural := 16#210000#;
  constant A_ROUTE   : natural := 16#300000#;
  constant A_LIST    : natural := 16#400000#;
  constant A_VLO     : natural := 16#800000#;
  constant A_VHI     : natural := 16#900000#;
  constant CHIP_ID_WORD : word_t := x"464D0001";  -- "FM", version 1

  subtype hdr_t is std_logic_vector(HDR_W-1 downto 0);
  subtype ent_t is std_logic_vector(ENT_W-1 downto 0);
  type hdr_array is array (natural range <>) of hdr_t;
  type ent_array is array (natural range <>) of ent_t;
  type slv48_array is array (natural range <>) of std_logic_vector(VAL_W-1 downto 0);
  type u16_array  is array (natural range <>) of unsigned(15 downto 0);
  type b8_array   is array (natural range <>) of std_logic_vector(7 downto 0);
  type hdr_addr_array is array (natural range <>) of natural range 0 to 2*M-1;
  type ent_addr_array is array (natural range <>) of natural range 0 to 2*LISTSZ-1;
  type dyn_addr_array is array (natural range <>) of natural range 0 to N_DYN-1;
  type fa_array   is array (natural range <>) of natural range 0 to M-1;

  -- ---------------- small configuration (registers, two banks) ----------------
  signal cfg_nlev   : u16_array(0 to 1) := (others => (others => '0'));
  signal cfg_c      : val_array(0 to 2*N_CONST_F-1) := (others => (others => '0'));
  signal cfg_in     : b8_array(0 to 2*N_IN-1) := (others => (others => '0'));
  signal cfg_out    : word_array(0 to 2*N_OUT-1) := (others => (others => '0'));
  signal cfg_gate   : u32_array(0 to 7) := (others => (others => '0'));
  signal cfg_tmo    : u32_array(0 to 1) := (others => (others => '0'));
  signal cfg_ksh    : u32_array(0 to 1) := (others => to_unsigned(2, 32));
  signal cfg_mode   : word_array(0 to 1) := (others => (others => '0'));
  signal cfg_chip   : u32_array(0 to 1) := (others => (others => '0'));
  signal ab         : natural range 0 to 1 := 0;        -- active bank
  signal irq_mask   : std_logic_vector(7 downto 0) := (others => '0');

  -- ---------------- configuration RAMs ----------------
  -- list RAM: common write port, one read port per copy
  signal lh_we  : std_logic := '0';
  signal lh_wa  : natural range 0 to 2*M-1 := 0;
  signal lh_wd  : hdr_t := (others => '0');
  signal lh_ra  : hdr_addr_array(0 to NCP-1) := (others => 0);
  signal lh_q   : hdr_array(0 to NCP-1);
  signal le_we  : std_logic := '0';
  signal le_wa  : natural range 0 to 2*LISTSZ-1 := 0;
  signal le_wd  : ent_t := (others => '0');
  signal le_ra  : ent_addr_array(0 to NCP-1) := (others => 0);
  signal le_q   : ent_array(0 to NCP-1);
  -- schedule, level ends, routing, export tables (one copy each)
  signal sc_we, lv_we, rt_we, ex_we, exm_we : std_logic := '0';
  signal sc_wa  : natural range 0 to 2*M-1 := 0;
  signal lv_wa  : natural range 0 to 2*N_LEV-1 := 0;
  signal rt_wa  : natural range 0 to 2*N_ROUTE-1 := 0;
  signal ex_wa  : natural range 0 to 2*N_EXP-1 := 0;
  signal sc_wd, lv_wd : std_logic_vector(15 downto 0) := (others => '0');
  signal rt_wd, ex_wd, exm_wd : word_t := (others => '0');
  signal sc_ra, sc_ra_u : natural range 0 to 2*M-1 := 0;           -- _u: user (scheduler / link)
  signal lv_ra, lv_ra_u : natural range 0 to 2*N_LEV-1 := 0;
  signal rt_ra, rt_ra_u : natural range 0 to 2*N_ROUTE-1 := 0;
  signal ex_ra, ex_ra_u : natural range 0 to 2*N_EXP-1 := 0;
  signal sc_q, lv_q : std_logic_vector(15 downto 0);
  signal rt_q, ex_q, exm_q : word_t;

  -- ---------------- copy command / commit ----------------
  signal commit_done : std_logic := '0';
  signal commit_pend : std_logic := '0';
  signal copy_req    : std_logic := '0';
  signal copy_busy   : std_logic := '0';
  signal cp_ra       : natural range 0 to COPY_N := 0;           -- copy read index
  signal cp_ph       : std_logic := '0';                          -- copy read slot: 0 copy, 1 link
  signal sync_now    : std_logic := '0';

  -- ---------------- values ----------------
  signal in_val  : val_array(0 to N_IN-1)  := (others => (others => '0'));
  signal in_lvl  : std_logic_vector(N_IN-1 downto 0) := (others => '0');
  signal fe_chg  : std_logic := '0';
  signal gate_a  : u32_array(0 to 3);                       -- gate times of the active bank
  signal imp_chg : std_logic := '0';
  -- value RAM (imports + FA results): single writer, one read port per copy
  signal vw_we   : std_logic := '0';
  signal vw_wa   : natural range 0 to N_DYN-1 := 0;
  signal vw_wd   : std_logic_vector(VAL_W-1 downto 0) := (others => '0');
  signal vr_a    : dyn_addr_array(0 to NCP-1) := (others => 0);
  signal vr_q    : slv48_array(0 to NCP-1);
  signal clr_busy : std_logic := '1';                          -- value RAM clear after reset
  -- auxiliary value port: requests and tag of the read that is in the RAM output register
  constant TAG_NONE : natural := 0;
  constant TAG_SPI  : natural := 1;
  constant TAG_EXP  : natural := 2;
  constant TAG_OUT  : natural := 3;
  signal spi_vreq  : std_logic := '0';
  signal spi_vaddr : natural range 0 to N_DYN-1 := 0;
  signal exp_vreq  : std_logic := '0';
  signal exp_vaddr : natural range 0 to N_DYN-1 := 0;
  signal aux_tag   : natural range 0 to 3 := TAG_NONE;
  signal aux_sel   : natural range 0 to 3 := TAG_NONE;
  signal aux_oidx  : natural range 0 to N_OUT-1 := 0;
  signal out_rr    : natural range 0 to N_OUT-1 := 0;
  signal out_step  : val_array(0 to N_OUT-1) := (others => (others => '0'));
  signal c_act     : val_array(0 to N_CONST_F-1);            -- C1-C8 of the active bank

  -- ---------------- engines / scheduler ----------------
  signal eng_start : std_logic_vector(B-1 downto 0) := (others => '0');
  signal eng_fa    : fa_array(0 to B-1) := (others => 0);
  signal eng_busy  : std_logic_vector(B-1 downto 0) := (others => '0');
  signal eng_req   : std_logic_vector(B-1 downto 0) := (others => '0');
  signal eng_gnt   : std_logic_vector(B-1 downto 0) := (others => '0');
  signal eng_wa    : fa_array(0 to B-1) := (others => 0);
  signal eng_wd    : val_array(0 to B-1) := (others => (others => '0'));
  signal eng_loop  : std_logic_vector(B-1 downto 0) := (others => '0');
  signal sched_idle : std_logic := '1';
  signal pass_busy  : std_logic := '0';
  signal pass_done  : std_logic := '0';

  -- ---------------- link ----------------
  signal imp_req   : std_logic := '0';
  signal imp_gnt   : std_logic := '0';
  signal imp_slot  : natural range 0 to N_IMP-1 := 0;
  signal imp_data  : val_t := (others => '0');
  signal link_idle : std_logic := '1';
  signal last_we   : std_logic := '0';
  signal last_wa, last_ra : natural range 0 to N_EXP-1 := 0;
  signal last_wd, last_q  : std_logic_vector(VAL_W-1 downto 0);

  -- ---------------- status ----------------
  signal st_loop_err : std_logic := '0';
  signal st_link_err : std_logic := '0';
  signal link_err_p  : std_logic := '0';

  -- ---------------- pins / link ----------------
  signal fe_pins   : std_logic_vector(N_IN-1 downto 0);
  signal out_core  : std_logic_vector(N_OUT-1 downto 0);
  signal oe_core   : std_logic_vector(N_OUT-1 downto 0);
  signal tx_en     : std_logic_vector(4 downto 0);
  signal rx_en     : std_logic_vector(7 downto 0);
  signal sync_s    : std_logic_vector(2 downto 0) := (others => '0');
  signal upd_s     : std_logic_vector(2 downto 0) := (others => '0');

  type pkt_array is array (natural range <>) of std_logic_vector(PKT_W-1 downto 0);
  signal tx_push   : std_logic_vector(4 downto 0) := (others => '0');
  signal tx_pkt    : pkt_array(0 to 4) := (others => (others => '0'));
  signal tx_full   : std_logic_vector(4 downto 0) := (others => '0');
  signal tx_clk_o, tx_d0_o, tx_d1_o : std_logic_vector(4 downto 0) := (others => '0');
  signal rx_valid  : std_logic_vector(7 downto 0) := (others => '0');
  signal rx_pkt    : pkt_array(0 to 7) := (others => (others => '0'));
  signal rx_ack    : std_logic_vector(7 downto 0) := (others => '0');
  signal rx_ovf    : std_logic_vector(7 downto 0) := (others => '0');

  -- ---------------- helpers ----------------
  function is_dyn(a : natural) return boolean is
  begin
    return a >= IMP_BASE and a < N_SRC;
  end function;

  -- value of a source that is held in registers (constants, C1-C8, inputs); 0 for the others
  impure function reg_val(a : natural) return val_t is
  begin
    if a >= SRC_C_BASE and a < SRC_C_BASE + N_CONST_F then
      return c_act(a - SRC_C_BASE);
    elsif a >= IN_BASE and a < IMP_BASE then
      return in_val(a - IN_BASE);
    else
      return (others => '0');
    end if;
  end function;

  -- level of a source held in registers (for dynamic sources the level is value /= 0)
  impure function reg_lvl(a : natural) return std_logic is
  begin
    if a = SRC_CONST_LO then
      return '0';
    elsif a = SRC_CONST_HI then
      return '1';
    elsif a >= IN_BASE and a < IMP_BASE then
      return in_lvl(a - IN_BASE);
    elsif reg_val(a) /= 0 then
      return '1';
    else
      return '0';
    end if;
  end function;

  -- i when it is a valid index of a table of n entries, else 0 (the copy runs over the longest table)
  function below(i, n : natural) return natural is
  begin
    if i < n then return i; else return 0; end if;
  end function;

  function bank_idx(bank, size, i : natural) return natural is
  begin
    return bank * size + i;
  end function;

begin
  -- ============================================================
  -- RAM instances
  -- ============================================================
  g_list : for c in 0 to NCP-1 generate
    u_hdr : entity work.fm_ram generic map (W => HDR_W, D => 2*M)
      port map (clk => clk, we => lh_we, wa => lh_wa, wd => lh_wd, ra => lh_ra(c), rq => lh_q(c));
    u_ent : entity work.fm_ram generic map (W => ENT_W, D => 2*LISTSZ)
      port map (clk => clk, we => le_we, wa => le_wa, wd => le_wd, ra => le_ra(c), rq => le_q(c));
    u_val : entity work.fm_ram generic map (W => VAL_W, D => N_DYN)
      port map (clk => clk, we => vw_we, wa => vw_wa, wd => vw_wd, ra => vr_a(c), rq => vr_q(c));
  end generate;

  u_sched : entity work.fm_ram generic map (W => 16, D => 2*M)
    port map (clk => clk, we => sc_we, wa => sc_wa, wd => sc_wd, ra => sc_ra, rq => sc_q);
  u_levend : entity work.fm_ram generic map (W => 16, D => 2*N_LEV)
    port map (clk => clk, we => lv_we, wa => lv_wa, wd => lv_wd, ra => lv_ra, rq => lv_q);
  u_route : entity work.fm_ram generic map (W => 32, D => 2*N_ROUTE)
    port map (clk => clk, we => rt_we, wa => rt_wa, wd => rt_wd, ra => rt_ra, rq => rt_q);
  u_exp : entity work.fm_ram generic map (W => 32, D => 2*N_EXP)
    port map (clk => clk, we => ex_we, wa => ex_wa, wd => ex_wd, ra => ex_ra, rq => ex_q);
  u_expm : entity work.fm_ram generic map (W => 32, D => 2*N_EXP)
    port map (clk => clk, we => exm_we, wa => ex_wa, wd => exm_wd, ra => ex_ra, rq => exm_q);
  u_last : entity work.fm_ram generic map (W => VAL_W, D => N_EXP)
    port map (clk => clk, we => last_we, wa => last_wa, wd => last_wd, ra => last_ra, rq => last_q);

  -- read address of the single-copy tables: the copy command or the user
  sc_ra <= ab * M + below(cp_ra, M)             when copy_busy = '1' else sc_ra_u;
  lv_ra <= ab * N_LEV + below(cp_ra, N_LEV)     when copy_busy = '1' else lv_ra_u;
  -- routing / export tables: during a copy the read port alternates, copy (cp_ph = 0) and link (cp_ph = 1),
  -- so the link keeps forwarding and importing while a copy runs
  rt_ra <= ab * N_ROUTE + below(cp_ra, N_ROUTE) when copy_busy = '1' and cp_ph = '0' else rt_ra_u;
  ex_ra <= ab * N_EXP + below(cp_ra, N_EXP)     when copy_busy = '1' and cp_ph = '0' else ex_ra_u;

  -- ============================================================
  -- Mode bits (active bank)
  -- ============================================================
  tx_en <= cfg_mode(ab)(12 downto 8);
  rx_en <= cfg_mode(ab)(23 downto 16);

  -- ============================================================
  -- Configuration, register file, commit / copy, readback
  -- ============================================================
  p_cfg : process (clk)
    variable a, sh, i, off, fa, k : natural;
    variable commit_req    : std_logic := '0';
    variable copy_i        : natural range 0 to COPY_N := 0;
    variable cp_v          : std_logic_vector(1 downto 0) := "00";   -- copy read in flight
    type ci_t is array (0 to 1) of natural range 0 to COPY_N;
    variable cp_i          : ci_t := (others => 0);
    variable rb_v          : std_logic_vector(1 downto 0) := "00";   -- list readback in flight
    variable rb_hdr        : std_logic_vector(1 downto 0) := "00";
    variable vrb_hi        : std_logic := '0';                        -- value readback: upper part
    variable v             : val_t;
    variable list_rd       : boolean;
  begin
    if rising_edge(clk) then
      commit_done <= '0';
      sync_now    <= '0';
      spi_vreq    <= '0';
      lh_we <= '0'; le_we <= '0'; sc_we <= '0'; lv_we <= '0'; rt_we <= '0'; ex_we <= '0'; exm_we <= '0';
      upd_s       <= upd_s(1 downto 0) & update_pin;
      if rst = '1' then
        ab <= 0; commit_req := '0'; copy_req <= '0'; copy_busy <= '0'; st_loop_err <= '0'; st_link_err <= '0';
        irq_mask <= (others => '0'); cp_v := "00"; rb_v := "00";
        -- both banks: every output = constant low and high-Z, no levels (no passes), no link ports,
        -- C1-C8 = 0; list and table RAM contents stay but are not used until configured again
        cfg_out <= (others => (others => '0')); cfg_nlev <= (others => (others => '0'));
        cfg_mode <= (others => (others => '0')); cfg_in <= (others => (others => '0'));
        cfg_c <= (others => (others => '0')); cfg_gate <= (others => (others => '0'));
        cfg_tmo <= (others => (others => '0')); cfg_ksh <= (others => to_unsigned(2, 32));
        cfg_chip <= (others => (others => '0'));
      else
        sh := 1 - ab;
        -- sticky status
        if eng_loop /= (eng_loop'range => '0') then st_loop_err <= '1'; end if;
        if link_err_p = '1' then st_link_err <= '1'; end if;

        -- commands
        if cmd_stb = '1' then
          case cmd_code is
            when x"10" => commit_req := '1';
            when x"11" => copy_req <= '1';
            when x"20" => sync_now <= '1';
            when x"30" => st_loop_err <= '0'; st_link_err <= '0';
            when others => null;
          end case;
        end if;
        if upd_s(2) = '0' and upd_s(1) = '1' then commit_req := '1'; end if;

        -- ---- list readback data (issued two clocks ago on the auxiliary list copy) ----
        if rb_v(1) = '1' then
          rd_data <= (others => '0');
          if rb_hdr(1) = '1' then
            rd_data(31 downto 16) <= lh_q(AUX)(21 downto 6);
            rd_data(5 downto 0)   <= lh_q(AUX)(5 downto 0);
          else
            rd_data(15 downto 0) <= le_q(AUX);
          end if;
        end if;
        -- ---- value readback data (auxiliary value port) ----
        if aux_tag = TAG_SPI then
          rd_data <= (others => '0');
          if vrb_hi = '1' then rd_data(15 downto 0) <= vr_q(AUX)(47 downto 32);
          else rd_data <= vr_q(AUX)(31 downto 0); end if;
        end if;

        -- ---- copy active -> shadow: write the data read two clocks ago ----
        if cp_v(1) = '1' then
          i := cp_i(1);
          if i < LISTSZ then
            le_we <= '1'; le_wa <= bank_idx(sh, LISTSZ, i); le_wd <= le_q(AUX);
          end if;
          if i < M then
            lh_we <= '1'; lh_wa <= bank_idx(sh, M, i); lh_wd <= lh_q(AUX);
            sc_we <= '1'; sc_wa <= bank_idx(sh, M, i); sc_wd <= sc_q;
          end if;
          if i < N_LEV then lv_we <= '1'; lv_wa <= bank_idx(sh, N_LEV, i); lv_wd <= lv_q; end if;
          if i < N_ROUTE then rt_we <= '1'; rt_wa <= bank_idx(sh, N_ROUTE, i); rt_wd <= rt_q; end if;
          if i < N_EXP then
            ex_we <= '1'; exm_we <= '1'; ex_wa <= bank_idx(sh, N_EXP, i); ex_wd <= ex_q; exm_wd <= exm_q;
          end if;
        end if;
        cp_v(1) := cp_v(0); cp_i(1) := cp_i(0); cp_v(0) := '0';
        rb_v(1) := rb_v(0); rb_hdr(1) := rb_hdr(0); rb_v(0) := '0';

        -- ---- readback requests ----
        list_rd := false;
        if rd_stb = '1' then
          a := to_integer(rd_addr);
          rd_data <= (others => '0');
          if a = A_ID then rd_data <= CHIP_ID_WORD;
          elsif a = A_STATUS then
            rd_data(0) <= '1' when ab = 1 else '0';
            rd_data(1) <= st_loop_err; rd_data(2) <= pass_busy;
            rd_data(3) <= copy_busy or copy_req; rd_data(4) <= st_link_err; rd_data(5) <= commit_req;
          elsif a = A_CHIP then rd_data <= std_logic_vector(cfg_chip(sh));
          elsif a = A_TIMEOUT then rd_data <= std_logic_vector(cfg_tmo(sh));
          elsif a = A_KSHIFT then rd_data <= std_logic_vector(cfg_ksh(sh));
          elsif a = A_MODE then rd_data <= cfg_mode(sh);
          elsif a >= A_GATE and a < A_GATE + 4 then rd_data <= std_logic_vector(cfg_gate(bank_idx(sh, 4, a - A_GATE)));
          elsif a >= A_OUTCFG and a < A_OUTCFG + N_OUT then rd_data <= cfg_out(bank_idx(sh, N_OUT, a - A_OUTCFG));
          elsif a >= A_LIST and a < A_LIST + LISTSZ then
            off := a - A_LIST; fa := off / LIST_LEN; k := off mod LIST_LEN;
            list_rd := true; rb_v(0) := '1';
            if k = 0 then
              rb_hdr(0) := '1'; lh_ra(AUX) <= bank_idx(sh, M, fa);
            else
              rb_hdr(0) := '0'; le_ra(AUX) <= bank_idx(sh, LISTSZ, off);
            end if;
          elsif a >= A_VLO and a < A_VLO + N_SRC then
            i := a - A_VLO; vrb_hi := '0';
            if is_dyn(i) then spi_vreq <= '1'; spi_vaddr <= i - IMP_BASE;
            else rd_data <= std_logic_vector(reg_val(i)(31 downto 0)); end if;
          elsif a >= A_VHI and a < A_VHI + N_SRC then
            i := a - A_VHI; vrb_hi := '1';
            if is_dyn(i) then spi_vreq <= '1'; spi_vaddr <= i - IMP_BASE;
            else rd_data(15 downto 0) <= std_logic_vector(reg_val(i)(47 downto 32)); end if;
          end if;
        end if;

        -- ---- copy: start when no pass and no link transaction is running ----
        if copy_busy = '1' then cp_ph <= not cp_ph; else cp_ph <= '0'; end if;
        if copy_req = '1' and copy_busy = '0' and sched_idle = '1' then
          copy_req <= '0'; copy_busy <= '1'; copy_i := 0; cp_ph <= '1';
          -- small registers in one step
          -- (static indices in all register writes: keeps synthesis from building RAMs of them)
          for bk in 0 to 1 loop
            if bk = sh then
              cfg_nlev(bk) <= cfg_nlev(1 - bk); cfg_tmo(bk) <= cfg_tmo(1 - bk); cfg_ksh(bk) <= cfg_ksh(1 - bk);
              cfg_mode(bk) <= cfg_mode(1 - bk); cfg_chip(bk) <= cfg_chip(1 - bk);
              for j in 0 to N_CONST_F-1 loop cfg_c(bk * N_CONST_F + j) <= cfg_c((1 - bk) * N_CONST_F + j); end loop;
              for j in 0 to N_IN-1 loop cfg_in(bk * N_IN + j) <= cfg_in((1 - bk) * N_IN + j); end loop;
              for j in 0 to N_OUT-1 loop cfg_out(bk * N_OUT + j) <= cfg_out((1 - bk) * N_OUT + j); end loop;
              for j in 0 to 3 loop cfg_gate(bk * 4 + j) <= cfg_gate((1 - bk) * 4 + j); end loop;
            end if;
          end loop;
        elsif copy_busy = '1' then
          if copy_i < COPY_N then
            if not list_rd and cp_ph = '1' then             -- next clock is a copy slot, aux list port free
              cp_ra <= copy_i;
              lh_ra(AUX) <= bank_idx(ab, M, below(copy_i, M));
              le_ra(AUX) <= bank_idx(ab, LISTSZ, below(copy_i, LISTSZ));
              cp_v(0) := '1'; cp_i(0) := copy_i;
              copy_i := copy_i + 1;
            end if;
          elsif cp_v = "00" then
            copy_busy <= '0';
          end if;
        end if;

        -- commit: swap banks between passes only
        if commit_req = '1' and commit_pend = '1' and sched_idle = '1' and copy_busy = '0' and copy_req = '0' then
          ab <= sh;
          commit_req := '0';
          commit_done <= '1';
        end if;
        commit_pend <= commit_req;

        -- register writes (shadow bank)
        if wr_stb = '1' and copy_busy = '0' then
          a := to_integer(wr_addr);
          if a = A_STATUS then
            if wr_data(1) = '1' then st_loop_err <= '0'; end if;
            if wr_data(4) = '1' then st_link_err <= '0'; end if;
          elsif a = A_CHIP then
            for bk in 0 to 1 loop if bk = sh then cfg_chip(bk) <= unsigned(wr_data); end if; end loop;
          elsif a = A_TIMEOUT then
            for bk in 0 to 1 loop if bk = sh then cfg_tmo(bk) <= unsigned(wr_data); end if; end loop;
          elsif a = A_KSHIFT then
            for bk in 0 to 1 loop if bk = sh then cfg_ksh(bk) <= unsigned(wr_data); end if; end loop;
          elsif a = A_MODE then
            for bk in 0 to 1 loop if bk = sh then cfg_mode(bk) <= wr_data; end if; end loop;
          elsif a = A_IRQMASK then irq_mask <= wr_data(7 downto 0);
          elsif a >= A_GATE and a < A_GATE + 4 then
            for j in 0 to 7 loop if j = bank_idx(sh, 4, a - A_GATE) then cfg_gate(j) <= unsigned(wr_data); end if; end loop;
          elsif a >= A_C and a < A_C + 2*N_CONST_F then
            i := bank_idx(sh, N_CONST_F, (a - A_C) / 2);
            for j in 0 to 2*N_CONST_F-1 loop
              if j = i then
                if (a - A_C) mod 2 = 0 then cfg_c(j)(31 downto 0) <= unsigned(wr_data);
                else cfg_c(j)(47 downto 32) <= unsigned(wr_data(15 downto 0)); end if;
              end if;
            end loop;
          elsif a >= A_INCFG and a < A_INCFG + N_IN then
            for j in 0 to 2*N_IN-1 loop if j = bank_idx(sh, N_IN, a - A_INCFG) then cfg_in(j) <= wr_data(7 downto 0); end if; end loop;
          elsif a >= A_OUTCFG and a < A_OUTCFG + N_OUT then
            for j in 0 to 2*N_OUT-1 loop if j = bank_idx(sh, N_OUT, a - A_OUTCFG) then cfg_out(j) <= wr_data; end if; end loop;
          elsif a = A_NLEV then
            for bk in 0 to 1 loop if bk = sh then cfg_nlev(bk) <= unsigned(wr_data(15 downto 0)); end if; end loop;
          elsif a >= A_LEVEND and a < A_LEVEND + N_LEV then
            lv_we <= '1'; lv_wa <= bank_idx(sh, N_LEV, a - A_LEVEND); lv_wd <= wr_data(15 downto 0);
          elsif a >= A_SCHED and a < A_SCHED + M then
            sc_we <= '1'; sc_wa <= bank_idx(sh, M, a - A_SCHED); sc_wd <= wr_data(15 downto 0);
          elsif a >= A_EXP and a < A_EXP + N_EXP then
            ex_we <= '1'; ex_wa <= bank_idx(sh, N_EXP, a - A_EXP); ex_wd <= wr_data;
            -- the mask table shares the write address: keep its old value by not writing it
          elsif a >= A_EXPM and a < A_EXPM + N_EXP then
            exm_we <= '1'; ex_wa <= bank_idx(sh, N_EXP, a - A_EXPM); exm_wd <= wr_data;
          elsif a >= A_ROUTE and a < A_ROUTE + N_ROUTE then
            rt_we <= '1'; rt_wa <= bank_idx(sh, N_ROUTE, a - A_ROUTE); rt_wd <= wr_data;
          elsif a >= A_LIST and a < A_LIST + LISTSZ then
            off := a - A_LIST; fa := off / LIST_LEN; k := off mod LIST_LEN;
            if k = 0 then
              lh_we <= '1'; lh_wa <= bank_idx(sh, M, fa);
              lh_wd <= wr_data(31 downto 16) & wr_data(5 downto 0);
            else
              le_we <= '1'; le_wa <= bank_idx(sh, LISTSZ, off); le_wd <= wr_data(15 downto 0);
            end if;
          end if;
        end if;
      end if;
    end if;
  end process;

  irq <= '1' when ((st_loop_err and irq_mask(1)) or (st_link_err and irq_mask(4))) = '1' else '0';

  -- ============================================================
  -- Input pin masking for link RX ports (dual-use pins)
  -- ============================================================
  p_pinmask : process (all)
  begin
    fe_pins <= in_pins;
    for r in 0 to N_RX-1 loop
      if rx_en(r) = '1' then
        fe_pins(N_IN-3-3*r)     <= '0';
        fe_pins(N_IN-3-3*r + 1) <= '0';
        fe_pins(N_IN-3-3*r + 2) <= '0';
      end if;
    end loop;
  end process;

  -- ============================================================
  -- Front ends: sync, edge detect, measurement, shared divider,
  -- gate classes, adaptive + global timeout
  -- ============================================================
  g_cact : for c in 0 to N_CONST_F-1 generate
    c_act(c) <= cfg_c(c) when ab = 0 else cfg_c(N_CONST_F + c);
  end generate;

  g_gate : for c in 0 to 3 generate
    gate_a(c) <= cfg_gate(c) when ab = 0 else cfg_gate(4 + c);
  end generate;

  p_fe : process (clk)
    type ts_array is array (0 to N_IN-1) of unsigned(TS_W-1 downto 0);
    type n_array  is array (0 to N_IN-1) of unsigned(23 downto 0);
    variable s1, s2, prev       : std_logic_vector(N_IN-1 downto 0) := (others => '0');
    variable start, last        : ts_array := (others => (others => '0'));
    variable n                  : n_array := (others => (others => '0'));
    variable running, have_res  : std_logic_vector(N_IN-1 downto 0) := (others => '0');
    variable pend               : std_logic_vector(N_IN-1 downto 0) := (others => '0');
    variable pend_n, res_n      : n_array := (others => (others => '0'));
    variable pend_c, res_c      : ts_array := (others => (others => '0'));
    variable now                : unsigned(TS_W-1 downto 0) := (others => '0');
    variable el                 : unsigned(TS_W-1 downto 0);
    variable gate               : unsigned(31 downto 0);
    variable cls                : natural;
    -- divider
    variable d_busy             : std_logic := '0';
    variable d_idx, d_cnt, rr   : natural range 0 to 63 := 0;
    variable cand_v             : std_logic := '0';
    variable cand_i             : natural range 0 to N_IN-1 := 0;
    variable d_rem              : unsigned(TS_W+1 downto 0);
    variable d_c                : unsigned(TS_W+1 downto 0);
    variable d_q                : val_t;
    variable d_n                : unsigned(23 downto 0);
    variable d_ts               : unsigned(TS_W-1 downto 0);
    -- scanner
    variable sc                 : natural := 0;
    variable prod               : unsigned(TS_W+23 downto 0);
    variable lim                : unsigned(TS_W+23 downto 0);
    variable ksh                : natural;
    variable chg                : std_logic;
    variable j                  : natural;
  begin
    if rising_edge(clk) then
      chg := '0';
      if rst = '1' then
        s1 := (others => '0'); s2 := (others => '0'); prev := (others => '0');
        running := (others => '0'); have_res := (others => '0'); pend := (others => '0');
        now := (others => '0'); d_busy := '0'; sc := 0; rr := 0;
        in_val <= (others => (others => '0'));
      else
        now := now + 1;
        prev := s2; s2 := s1; s1 := fe_pins;
        for i in 0 to N_IN-1 loop
          -- level change of an input whose level is used by an ADD/SUB
          if s2(i) /= prev(i) and cfg_in(ab * N_IN + i)(4) = '1' then chg := '1'; end if;
          if s2(i) = '1' and prev(i) = '0' then              -- rising edge
            if running(i) = '0' then
              running(i) := '1'; start(i) := now; n(i) := (others => '0');
            else
              n(i) := n(i) + 1;
              el := now - start(i);
              cls := to_integer(unsigned(cfg_in(ab * N_IN + i)(1 downto 0)));
              gate := gate_a(cls);
              if resize(el, 33) >= resize(gate, 33) then
                pend(i) := '1'; pend_n(i) := n(i); pend_c(i) := el;
                start(i) := now; n(i) := (others => '0');
              end if;
            end if;
            last(i) := now;
          end if;
        end loop;
        in_lvl <= s2;

        -- shared divider: value = floor(n * 2^48 / c), DIV_STEPS bits per clock
        -- candidate search: one input per clock, round robin (runs while the divider works)
        if cand_v = '0' then
          if pend(rr) = '1' then cand_v := '1'; cand_i := rr; end if;
          rr := (rr + 1) mod N_IN;
        end if;
        if d_busy = '0' then
          if cand_v = '1' then
            cand_v := '0';
            if pend(cand_i) = '1' then                       -- not cancelled by a timeout meanwhile
              d_busy := '1'; d_idx := cand_i;
              for ii in 0 to N_IN-1 loop if ii = cand_i then pend(ii) := '0'; end if; end loop;
              d_n := pend_n(cand_i); d_ts := pend_c(cand_i);
              d_rem := resize(pend_n(cand_i), TS_W+2); d_c := resize(pend_c(cand_i), TS_W+2);
              d_q := (others => '0'); d_cnt := VAL_W;
            end if;
          end if;
        else
          for s in 1 to DIV_STEPS loop
            if d_cnt > 0 then
              d_rem := shift_left(d_rem, 1);
              d_q := shift_left(d_q, 1);
              if d_rem >= d_c then
                d_rem := d_rem - d_c; d_q(0) := '1';
              end if;
              d_cnt := d_cnt - 1;
            end if;
          end loop;
          if d_cnt = 0 then
            d_busy := '0';
            if running(d_idx) = '1' then
              if in_val(d_idx) /= d_q then chg := '1'; end if;
              for ii in 0 to N_IN-1 loop if ii = d_idx then in_val(ii) <= d_q; end if; end loop;
              for ii in 0 to N_IN-1 loop
                if ii = d_idx then res_n(ii) := d_n; res_c(ii) := d_ts; have_res(ii) := '1'; end if;
              end loop;
            end if;
          end if;
        end if;

        -- timeout scanner: one input per clock
        if running(sc) = '1' then
          el := now - last(sc);
          ksh := to_integer(cfg_ksh(ab)(1 downto 0));
          prod := resize(el * res_n(sc), TS_W+24);
          lim  := shift_left(resize(res_c(sc), TS_W+24), ksh);
          if (cfg_tmo(ab) /= 0 and resize(el, 33) > resize(cfg_tmo(ab), 33))
             or (have_res(sc) = '1' and prod > lim) then
            running(sc) := '0'; have_res(sc) := '0'; pend(sc) := '0';
            if in_val(sc) /= 0 then chg := '1'; end if;
            for ii in 0 to N_IN-1 loop if ii = sc then in_val(ii) <= (others => '0'); end if; end loop;
          end if;
        end if;
        sc := (sc + 1) mod N_IN;
      end if;
      fe_chg <= chg;
    end if;
  end process;

  -- ============================================================
  -- Sum engines (pipelined)
  --   clock t   : entry address issued to the engine's list copy
  --   clock t+2 : entry (source address) arrives: register source -> value now,
  --               import / FA source -> address to the engine's value copy
  --   clock t+4 : value arrives and is added
  -- ============================================================
  g_eng : for e in 0 to B-1 generate
    p_eng : process (clk)
      type st_t is (S_IDLE, S_H1, S_H2, S_ACC, S_FIN, S_GNT);
      variable st    : st_t := S_IDLE;
      variable fa    : natural range 0 to M-1 := 0;
      variable len   : natural range 0 to 63 := 0;
      variable k     : natural range 0 to 64 := 0;     -- next entry to issue
      variable asrc  : natural := 0;
      variable alvl  : std_logic := '0';
      variable apend : natural range 0 to 2 := 0;     -- ADD/SUB value read in flight
      variable acc   : unsigned(VAL_W+7 downto 0);
      variable src   : natural;
      variable lp    : std_logic;
      variable iv    : std_logic_vector(3 downto 0) := (others => '0');   -- issue history
      -- stage B result, two deep (to line up with the value RAM latency)
      variable b0_dyn, b1_dyn   : boolean := false;
      variable b0_val, b1_val   : val_t := (others => '0');
      variable addv  : val_t;
      variable hdr   : hdr_t;
    begin
      if rising_edge(clk) then
        eng_loop(e) <= '0';
        if rst = '1' then
          st := S_IDLE; eng_busy(e) <= '0'; eng_req(e) <= '0'; iv := (others => '0'); apend := 0;
        else
          case st is
            when S_IDLE =>
              if eng_start(e) = '1' then
                fa := eng_fa(e); eng_busy(e) <= '1';
                lh_ra(e) <= ab * M + eng_fa(e);
                st := S_H1;
              end if;
            when S_H1 =>
              st := S_H2;                                   -- header RAM read
            when S_H2 =>
              hdr  := lh_q(e);
              len  := to_integer(unsigned(hdr(5 downto 0)));
              asrc := to_integer(unsigned(hdr(21 downto 6)));
              acc := (others => '0'); lp := '0'; k := 1; iv := (others => '0');
              b0_dyn := false; b1_dyn := false; b0_val := (others => '0'); b1_val := (others => '0');
              if is_dyn(asrc) then
                vr_a(e) <= asrc - IMP_BASE; apend := 1;      -- level = value /= 0, read below
              else
                alvl := reg_lvl(asrc); apend := 0;
              end if;
              if len > 0 then                                -- issue entry 1
                le_ra(e) <= ab * LISTSZ + fa * LIST_LEN + 1; k := 2; iv(0) := '1';
              end if;
              st := S_ACC;
            when S_ACC =>
              -- ADD/SUB source value (read issued in S_H2)
              if apend = 2 then
                if unsigned(vr_q(e)) /= 0 then alvl := '1'; else alvl := '0'; end if;
                apend := 0;
              elsif apend = 1 then
                apend := 2;
              end if;
              -- stage C: add the value of the entry issued four clocks ago
              if iv(3) = '1' then
                if b1_dyn then addv := unsigned(vr_q(e)); else addv := b1_val; end if;
                acc := acc + resize(addv, acc'length);
              end if;
              b1_dyn := b0_dyn; b1_val := b0_val;
              -- stage B: decode the entry issued two clocks ago
              b0_dyn := false; b0_val := (others => '0');
              if iv(1) = '1' then
                src := to_integer(unsigned(le_q(e)));
                if src >= FA_BASE and src < N_SRC and (src - FA_BASE) >= fa
                   and cfg_mode(ab)(1) = '0' then
                  lp := '1';                                 -- loop: entry reads as 0
                elsif is_dyn(src) then
                  b0_dyn := true; vr_a(e) <= src - IMP_BASE;
                else
                  b0_val := reg_val(src);
                end if;
              end if;
              -- issue the next entry
              iv := iv(2 downto 0) & '0';
              if k <= len and k < LIST_LEN then
                le_ra(e) <= ab * LISTSZ + fa * LIST_LEN + k; k := k + 1; iv(0) := '1';
              end if;
              if iv = "0000" and apend = 0 then st := S_FIN; end if;
            when S_FIN =>
              eng_wa(e) <= fa;
              if alvl = '1' then                             -- SUB: max(0, K - sum)
                if acc >= resize(K_FS, acc'length) then eng_wd(e) <= (others => '0');
                else eng_wd(e) <= resize(resize(K_FS, acc'length) - acc, VAL_W); end if;
              else                                           -- ADD: min(sum, K)
                if acc >= resize(K_FS, acc'length) then eng_wd(e) <= K_FS;
                else eng_wd(e) <= resize(acc, VAL_W); end if;
              end if;
              eng_req(e) <= '1'; eng_loop(e) <= lp;
              st := S_GNT;
            when S_GNT =>                                    -- wait until the result is written
              if eng_gnt(e) = '1' then
                eng_req(e) <= '0'; eng_busy(e) <= '0'; st := S_IDLE;
              end if;
          end case;
        end if;
      end if;
    end process;
  end generate;

  -- ============================================================
  -- Value RAM writer: engine results and link imports, one write per clock,
  -- to all copies; clears the value RAM after reset
  -- ============================================================
  p_vwr : process (clk)
    variable rr    : natural range 0 to B-1 := 0;
    variable e     : natural range 0 to B-1;
    variable clr_i : natural range 0 to N_DYN := 0;
    variable done_w : boolean;
  begin
    if rising_edge(clk) then
      vw_we <= '0';
      eng_gnt <= (others => '0');
      imp_gnt <= '0';
      if rst = '1' then
        clr_busy <= '1'; clr_i := 0; rr := 0;
      elsif clr_busy = '1' then
        vw_we <= '1'; vw_wa <= clr_i; vw_wd <= (others => '0');
        if clr_i = N_DYN - 1 then clr_busy <= '0'; else clr_i := clr_i + 1; end if;
      else
        done_w := false;
        if imp_req = '1' and imp_gnt = '0' then
          vw_we <= '1'; vw_wa <= imp_slot; vw_wd <= std_logic_vector(imp_data);
          imp_gnt <= '1'; done_w := true;
        else
          for t in 0 to B-1 loop
            e := (rr + t) mod B;
            if not done_w and eng_req(e) = '1' and eng_gnt(e) = '0' then
              vw_we <= '1'; vw_wa <= N_IMP + eng_wa(e); vw_wd <= std_logic_vector(eng_wd(e));
              eng_gnt(e) <= '1'; done_w := true;
              rr := (e + 1) mod B;
            end if;
          end loop;
        end if;
      end if;
    end if;
  end process;

  -- ============================================================
  -- Auxiliary value port: SPI readback > export scan > output NCO refresh
  -- ============================================================
  p_aux_sel : process (all)
    variable w : word_t;
    variable s : natural;
  begin
    w := cfg_out(ab * N_OUT + out_rr);
    s := to_integer(unsigned(w(15 downto 0)));
    if spi_vreq = '1' then
      aux_sel <= TAG_SPI; vr_a(AUX) <= spi_vaddr;
    elsif exp_vreq = '1' then
      aux_sel <= TAG_EXP; vr_a(AUX) <= exp_vaddr;
    elsif is_dyn(s) then
      aux_sel <= TAG_OUT; vr_a(AUX) <= s - IMP_BASE;
    else
      aux_sel <= TAG_NONE; vr_a(AUX) <= 0;
    end if;
  end process;

  p_aux_reg : process (clk)
  begin
    if rising_edge(clk) then
      aux_tag  <= aux_sel;
      aux_oidx <= out_rr;
      if aux_sel = TAG_OUT or aux_sel = TAG_NONE then
        out_rr <= (out_rr + 1) mod N_OUT;
      end if;
    end if;
  end process;

  -- ============================================================
  -- Scheduler: passes on change (or free-running), dependency levels,
  -- schedule read ahead into a small queue, dynamic distribution over the engines
  -- ============================================================
  p_sched : process (clk)
    type st_t is (S_IDLE, S_LEV, S_LEVW, S_LEVEL, S_WAIT);
    variable st     : st_t := S_IDLE;
    variable dirty  : std_logic := '0';
    variable lev    : natural := 0;
    variable rdp    : natural range 0 to M := 0;         -- next schedule index to read
    variable lend   : natural range 0 to M := 0;
    variable nlev   : natural := 0;
    variable rv     : std_logic_vector(1 downto 0) := "00";   -- schedule reads in flight
    type q_t is array (0 to 3) of natural range 0 to M-1;
    variable q      : q_t := (others => 0);
    variable qn     : natural range 0 to 4 := 0;
    variable inflight : natural range 0 to 2;
    variable allidle, gave : boolean;
    variable fa_id  : natural;
  begin
    if rising_edge(clk) then
      eng_start <= (others => '0');
      pass_done <= '0';
      if rst = '1' then
        st := S_IDLE; dirty := '0'; sched_idle <= '1'; pass_busy <= '0'; rv := "00"; qn := 0;
      else
        if fe_chg = '1' or imp_chg = '1' or commit_done = '1' then dirty := '1'; end if;
        nlev := to_integer(cfg_nlev(ab));
        case st is
          when S_IDLE =>
            if (dirty = '1' or cfg_mode(ab)(0) = '1') and commit_done = '0' and commit_pend = '0'
               and copy_req = '0' and copy_busy = '0' and clr_busy = '0' then
              dirty := '0'; lev := 0; rdp := 0; qn := 0; rv := "00";
              sched_idle <= '0'; pass_busy <= '1';
              if nlev = 0 then
                st := S_WAIT;
              else
                lv_ra_u <= ab * N_LEV; st := S_LEV;
              end if;
            else
              sched_idle <= '1';
            end if;
          when S_LEV =>
            st := S_LEVW;                                    -- level end read
          when S_LEVW =>
            lend := minimum(to_integer(unsigned(lv_q)), M);
            st := S_LEVEL;
          when S_LEVEL =>
            -- schedule data issued two clocks ago
            if rv(1) = '1' then
              fa_id := to_integer(unsigned(sc_q));
              if fa_id < M then q(qn) := fa_id; qn := qn + 1; end if;   -- ids >= M are skipped
            end if;
            rv(1) := rv(0); rv(0) := '0';
            -- hand the oldest queued FA to a free engine
            gave := false;
            if qn > 0 then
              for e in 0 to B-1 loop
                if not gave and eng_busy(e) = '0' and eng_start(e) = '0' then
                  eng_start(e) <= '1'; eng_fa(e) <= q(0);
                  q(0 to 2) := q(1 to 3); qn := qn - 1; gave := true;
                end if;
              end loop;
            end if;
            -- read ahead
            inflight := 0;
            if rv(1) = '1' then inflight := inflight + 1; end if;
            if rdp < lend and qn + inflight < 3 then
              sc_ra_u <= ab * M + rdp; rdp := rdp + 1; rv(0) := '1';
            end if;
            -- level finished: everything read, handed out, computed and written
            allidle := (not gave) and qn = 0 and rv = "00" and rdp >= lend
                       and (eng_busy = (eng_busy'range => '0'))
                       and (eng_start = (eng_start'range => '0'));
            if allidle then
              lev := lev + 1;
              if lev >= nlev or lev >= N_LEV then
                st := S_WAIT;
              else
                lv_ra_u <= ab * N_LEV + lev; st := S_LEV;
              end if;
            end if;
          when S_WAIT =>
            pass_done <= '1'; pass_busy <= '0';
            st := S_IDLE;
        end case;
      end if;
    end if;
  end process;

  -- ============================================================
  -- Outputs: NCO (48 bit), raw pass-through, constants, SYNC
  -- ============================================================
  p_out : process (clk)
    type acc_array is array (0 to N_OUT-1) of val_t;
    variable acc : acc_array := (others => (others => '0'));
    variable w   : word_t;
    variable s   : natural;
    variable sync_rise : std_logic;
    variable stepv : val_t;
  begin
    if rising_edge(clk) then
      sync_s <= sync_s(1 downto 0) & sync_pin;
      sync_rise := (sync_s(1) and not sync_s(2)) or sync_now;
      if aux_tag = TAG_OUT then
        for o in 0 to N_OUT-1 loop
          if o = aux_oidx then out_step(o) <= unsigned(vr_q(AUX)); end if;
        end loop;
      end if;
      if rst = '1' then
        acc := (others => (others => '0'));
        out_core <= (others => '0'); oe_core <= (others => '0');
      else
        for o in 0 to N_OUT-1 loop
          w := cfg_out(ab * N_OUT + o);
          s := to_integer(unsigned(w(15 downto 0)));
          if sync_rise = '1' and w(17) = '1' then
            acc(o) := (others => '0');
          elsif s >= SRC_C_BASE and not (s >= IN_BASE and s < IMP_BASE) then
            if is_dyn(s) then stepv := out_step(o);
            elsif s >= SRC_C_BASE and s < SRC_C_BASE + N_CONST_F then stepv := c_act(s - SRC_C_BASE);
            else stepv := (others => '0'); end if;
            acc(o) := acc(o) + stepv;
          end if;
        end loop;
        for o in 0 to N_OUT-1 loop
          w := cfg_out(ab * N_OUT + o);
          s := to_integer(unsigned(w(15 downto 0)));
          if s = SRC_CONST_LO then out_core(o) <= '0';
          elsif s = SRC_CONST_HI then out_core(o) <= '1';
          elsif s >= IN_BASE and s < IMP_BASE then out_core(o) <= '0';  -- raw path is combinational below
          else out_core(o) <= acc(o)(VAL_W-1);
          end if;
          oe_core(o) <= w(16);
        end loop;
      end if;
    end if;
  end process;

  -- final output pins: raw pass-through (combinational from the pin), link TX ports
  p_outmux : process (all)
    variable w : word_t;
    variable s : natural;
  begin
    for o in 0 to N_OUT-1 loop
      w := cfg_out(ab * N_OUT + o);
      s := to_integer(unsigned(w(15 downto 0)));
      if s >= IN_BASE and s < IMP_BASE then
        out_pins(o) <= in_pins(s - IN_BASE);
      else
        out_pins(o) <= out_core(o);
      end if;
      out_oe(o) <= oe_core(o);
    end loop;
    for t in 0 to N_TX-1 loop
      if tx_en(t) = '1' then
        out_pins(N_OUT-3-3*t)     <= tx_clk_o(t);
        out_pins(N_OUT-3-3*t + 1) <= tx_d0_o(t);
        out_pins(N_OUT-3-3*t + 2) <= tx_d1_o(t);
        out_oe(N_OUT-3-3*t)       <= '1';
        out_oe(N_OUT-3-3*t + 1)   <= '1';
        out_oe(N_OUT-3-3*t + 2)   <= '1';
      end if;
    end loop;
  end process;

  -- ============================================================
  -- Value link: serialisers and link core
  -- ============================================================
  g_tx : for t in 0 to N_TX-1 generate
    u_tx : entity work.fm_link_tx
      port map (clk => clk, rst => rst, push => tx_push(t), pkt_in => tx_pkt(t), full => tx_full(t),
                lclk => tx_clk_o(t), ld0 => tx_d0_o(t), ld1 => tx_d1_o(t));
  end generate;

  g_rx : for r in 0 to N_RX-1 generate
    signal en_clk, en_d0, en_d1 : std_logic;
  begin
    en_clk <= in_pins(N_IN-3-3*r)     and rx_en(r);
    en_d0  <= in_pins(N_IN-3-3*r + 1) and rx_en(r);
    en_d1  <= in_pins(N_IN-3-3*r + 2) and rx_en(r);
    u_rx : entity work.fm_link_rx
      port map (clk => clk, rst => rst, lclk => en_clk, ld0 => en_d0, ld1 => en_d1,
                pkt_out => rx_pkt(r), valid => rx_valid(r), ack => rx_ack(r), ovf => rx_ovf(r));
  end generate;

  -- one transaction at a time: a received packet (route lookup, forward, import)
  -- or one export entry (table read, value read, compare, send)
  p_link : process (clk)
    type st_t is (L_IDLE, L_RT1, L_RT2, L_IMPW, L_E1, L_E2, L_E3, L_E4);
    variable st      : st_t := L_IDLE;
    variable rr      : natural range 0 to 7 := 0;
    variable p       : std_logic_vector(PKT_W-1 downto 0);
    variable gid     : natural;
    variable rw      : word_t;
    variable mask    : std_logic_vector(4 downto 0);
    variable slot    : natural;
    variable v       : val_t;
    variable scan    : std_logic := '0';
    variable rescan  : std_logic := '0';
    variable ei      : natural range 0 to N_EXP-1 := 0;
    variable ew, em  : word_t;
    variable s       : natural;
    variable chg, err: std_logic;
    variable ok, took : boolean;
    variable r       : natural;
  begin
    if rising_edge(clk) then
      tx_push <= (others => '0');
      rx_ack  <= (others => '0');
      last_we <= '0';
      chg := '0'; err := '0';
      if rst = '1' then
        st := L_IDLE; scan := '0'; rescan := '0'; ei := 0; imp_req <= '0'; exp_vreq <= '0';
        link_idle <= '1';
      else
        if rx_ovf /= (rx_ovf'range => '0') then err := '1'; end if;
        if pass_done = '1' then
          if scan = '1' then rescan := '1'; else scan := '1'; ei := 0; end if;
        end if;
        case st is
          when L_IDLE =>
            took := false;
            if copy_busy = '0' or cp_ph = '0' then          -- the next clock's table read is the link's
              for t in 0 to N_RX-1 loop
                r := (rr + t) mod N_RX;
                if not took and rx_valid(r) = '1' and rx_ack(r) = '0' then
                  took := true;
                  rx_ack(r) <= '1';
                  rr := (r + 1) mod N_RX;
                  p := rx_pkt(r);
                  if unsigned(p(79 downto 70)) /= cfg_chip(ab)(9 downto 0) then   -- own packets are dropped
                    gid := to_integer(unsigned(p(69 downto 54)));
                    if gid < N_ROUTE then
                      rt_ra_u <= ab * N_ROUTE + gid; st := L_RT1;
                    else
                      err := '1';
                    end if;
                  end if;
                end if;
              end loop;
              if not took and scan = '1' then
                ex_ra_u <= ab * N_EXP + ei; last_ra <= ei; st := L_E1;
              end if;
            end if;
          when L_RT1 =>
            st := L_RT2;
          when L_RT2 =>
            rw := rt_q;
            mask := rw(4 downto 0) and tx_en;
            for tt in 0 to N_TX-1 loop
              if mask(tt) = '1' then
                if tx_full(tt) = '1' then err := '1';
                else tx_push(tt) <= '1'; tx_pkt(tt) <= p; end if;
              end if;
            end loop;
            st := L_IDLE;
            if rw(8) = '1' then
              slot := to_integer(unsigned(rw(31 downto 16)));
              if slot < N_IMP then
                imp_req <= '1'; imp_slot <= slot; imp_data <= unsigned(p(53 downto 6));
                chg := '1'; st := L_IMPW;
              end if;
            end if;
          when L_IMPW =>
            if imp_gnt = '1' then imp_req <= '0'; st := L_IDLE; end if;
          when L_E1 =>
            st := L_E2;
          when L_E2 =>
            ew := ex_q; em := exm_q;
            if em(8) = '1' then
              s := to_integer(unsigned(ew(15 downto 0)));
              if is_dyn(s) then
                exp_vreq <= '1'; exp_vaddr <= s - IMP_BASE; st := L_E3;
              else
                v := reg_val(s); st := L_E4;
              end if;
            else
              st := L_E4; v := unsigned(last_q);              -- disabled entry: nothing to send
            end if;
          when L_E3 =>
            if aux_tag = TAG_EXP then
              v := unsigned(vr_q(AUX)); exp_vreq <= '0'; st := L_E4;
            end if;
          when L_E4 =>
            if em(8) = '1' and v /= unsigned(last_q) then
              mask := em(4 downto 0) and tx_en;
              ok := true;
              for tt in 0 to N_TX-1 loop
                if mask(tt) = '1' and tx_full(tt) = '1' then ok := false; end if;
              end loop;
              if ok then
                for tt in 0 to N_TX-1 loop
                  if mask(tt) = '1' then
                    tx_push(tt) <= '1';
                    tx_pkt(tt) <= make_pkt(cfg_chip(ab)(9 downto 0), unsigned(ew(31 downto 16)), v);
                  end if;
                end loop;
                last_we <= '1'; last_wa <= ei; last_wd <= std_logic_vector(v);
              else
                rescan := '1';                               -- retry after this scan
              end if;
            end if;
            if ei = N_EXP - 1 then
              ei := 0;
              if rescan = '1' then rescan := '0'; else scan := '0'; end if;
            else
              ei := ei + 1;
            end if;
            st := L_IDLE;
        end case;
        if st = L_IDLE then link_idle <= '1'; else link_idle <= '0'; end if;
      end if;
      imp_chg    <= chg;
      link_err_p <= err;
    end if;
  end process;

end architecture;
