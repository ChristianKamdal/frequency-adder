"""Register map and SPI commands of the frequency matrix chip (src/matrix/rtl/fm_core.vhd).

SPI frames (CS_N low for the whole frame, mode 0, MSB first):
  WRITE : 0x02, 24-bit word address, then 32-bit words (address auto-increments)
  READ  : 0x03, 24-bit word address, 8 dummy bits, then 32-bit words
  0x10 COMMIT, 0x11 COPY active -> shadow, 0x20 SYNC NOW, 0x30 CLEAR STATUS, 0x40 / 0x41 QUAD ON / OFF
"""
CMD_WRITE = 0x02
CMD_READ = 0x03
CMD_COMMIT = 0x10
CMD_COPY = 0x11
CMD_SYNC = 0x20
CMD_CLEAR = 0x30
CMD_QUAD_ON = 0x40
CMD_QUAD_OFF = 0x41

A_ID = 0x000000
A_STATUS = 0x000002
A_CHIP = 0x000003
A_TIMEOUT = 0x000004
A_KSHIFT = 0x000005
A_MODE = 0x000006
A_IRQMASK = 0x000007
A_GATE = 0x000008      # 4 words
A_C = 0x000010         # C1..C8: low 32 bits, high 16 bits
A_INCFG = 0x000100     # + input
A_OUTCFG = 0x000200    # + output
A_NLEV = 0x001000
A_LEVEND = 0x001001    # + level
A_SCHED = 0x002000     # + position
A_EXP = 0x200000
A_EXPM = 0x210000
A_ROUTE = 0x300000
A_LIST = 0x400000      # + fa * 64 + k
A_VLO = 0x800000       # + source: live value bits 31..0
A_VHI = 0x900000       # + source: live value bits 47..32

CHIP_ID = 0x464D0001

# STATUS bits
ST_BANK = 1 << 0
ST_LOOP = 1 << 1
ST_PASS_BUSY = 1 << 2
ST_COPY_BUSY = 1 << 3
ST_LINK_ERR = 1 << 4
ST_COMMIT_PEND = 1 << 5

# MODE bits
MODE_FREE_RUN = 1 << 0
MODE_ALLOW_LOOPS = 1 << 1

# INCFG bits
IN_GATE_MASK = 0x3
IN_LEVEL_USED = 1 << 4

# OUTCFG bits
OUT_SRC_MASK = 0xFFFF
OUT_ENABLE = 1 << 16
OUT_FOLLOW_SYNC = 1 << 17


def list_header(length, addsub_src):
    return ((addsub_src & 0xFFFF) << 16) | (length & 0x3F)
