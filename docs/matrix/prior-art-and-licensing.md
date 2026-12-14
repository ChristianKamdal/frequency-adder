# Prior art and licensing – findings (2026-12-13)

Quick searches, not a patent search or a legal opinion. Recorded so a later session does not have to redo them.

## Is there a chip like this?

No identical chip found. Related families, each sharing one idea:

| Family | Shared idea | Difference |
|---|---|---|
| Pulse-stream neural chips (Edinburgh / Oxford, Murray, Tarassenko, Hamilton; 1988–1993, e.g. EPSILON) | a value is a pulse rate; arithmetic directly on pulse streams | analogue arithmetic (varies with silicon), neural networks, research only |
| Stochastic computing (e.g. UCLA 14 nm programmable SC accelerator) | values as bit streams, tiny arithmetic | approximate (probabilities estimated over time) |
| Neuromorphic spiking chips (Intel Loihi 2, SpiNNaker2, IBM TrueNorth, Innatera Pulsar – commercial since May 2025) | rate coding; packet links with multicast routing tables between chips | spikes are internal events, not a frequency pin interface; neuron dynamics, not exact addition |
| Field-programmable analogue arrays (Anadigm; Aspinity AML100) | configurable blocks + programmable routing | voltages, not frequencies |
| Pulse-domain arithmetic research and patents (US 10,608,660 "Pulsed based arithmetic units"; US 6,157,672 "Pulse modulation operation circuit"; MIT 2012 thesis on integrate-and-fire pulse processing) | adders and multipliers on pulse trains | building blocks, not a programmable array |
| Frequency counters, NCO / DDS chips | measure or generate one frequency | no computation |

**What appears new is the combination:** exact digital values behind a frequency interface (48 bits, clipped
ADD/SUB against K), tens of thousands of such adders in a netlist-configured array with free fan-out,
lossless chaining of chips over a value link, and input pins that are also logic levels.

**Before patenting or publishing:** a patent attorney's search should start with pulse-domain arithmetic,
pulse-stream neural hardware and stochastic computing. US 6,157,672 (granted 2000) has very likely expired;
US 10,608,660 is recent.

## Licensed parts in the design

| Part | Licence situation |
|---|---|
| RTL (`src/matrix/rtl`), board top level, Python model, generators | own work, no third-party code |
| FPGA clocking (MMCM, BUFG, BUFGMUX) | device primitives, no IP core licence |
| Vivado for Artix-7 12T–200T | free ML Standard Edition (no licence since 2016.x) |
| KiCad symbols, footprints, 3D models | CC-BY-SA 4.0 with an exception: designs and generated files are free of the licence |
| FT2232H USB IDs | FTDI's default VID/PID; FTDI issues product IDs under its VID free of charge; the USB-IF logo needs certification only if used |
| SPI, quad SPI, JTAG (IEEE 1149.1), USB 2.0, LVDS | standards, no licence to implement |
| GHDL, Yosys, nextpnr, Freerouting | open-source tools; their licences do not cover the designs made with them |
| **ASIC: foundry design kit, standard cells, I/O pads, SRAM memory compiler** | **licensed** with the process (NDA), usually through Europractice for small European companies |
| **ASIC: PLL (proposal)** | licensed hard macro, or an in-house digital PLL (see architecture.md) |
| ASIC: TDC (proposal) | can be designed in-house |
| ASIC: chip design software | licensed (Cadence / Synopsys, via Europractice), or open-source flows (OpenROAD) where the process supports them |

The repository has **no LICENSE file**, so all rights are reserved by default. Decide one before publishing.

## Sources

- Murray, Hamilton, Reekie, Tarassenko, pulse-stream arithmetic and pulse-firing neural chips (NIPS 1988, 1989; EPSILON, NIPS 1992)
- Romaszkan et al., programmable stochastic-computing NN accelerator, 14 nm (UCLA NanoCAD)
- Intel Loihi 2 technology brief; Innatera Pulsar launch (IEEE Spectrum, 21 May 2025)
- IEEE TechNav, field programmable analog arrays; Aspinity AML100
- US 10,608,660; US 6,157,672
- AMD UG973 (Vivado editions and supported devices); kicad.org/libraries/license; FTDI knowledge base (VID/PID)
