# Presentation: the frequency matrix chip (2026-12-15)

Overview deck, 24 slides. It covers how the technology works, the value link and its reach, the input window
and clock speed, market position, the clock multiplier and FPGA status, experiments 1–4 with result
figures, power, and next steps.

**Live, editable version:** the claude.ai deck https://claude.ai/artifact/AAsJ1LLnmtQwi1eAPt9PEB (private to
the owner until shared). This folder is a copy of it taken on 2026-12-15. Edits made in either place are not
synced to the other.

## Files

| File | What it is |
|---|---|
| `frequency-matrix-chip.pdf` | the slides as a PDF, 1920 × 1080 pages (no speaker notes) |
| `index.html` | all slides in one page, each with its speaker note under it; open in a browser |
| `slides/*.html` | slide sources, one `<section>` per slide; `<aside>` is the speaker note |
| `deck.json` | slide order and sections |
| `deck.css` | styles (Layer 10 colours) |
| `img/` | pictures used by the slides (copies of repo figures, see below) |
| `build.py` | rebuilds `index.html` from the sources; `--pdf` also rebuilds the PDF (needs Playwright) |

Pictures and where they come from:

- `img/block-diagram-link.png` ← `docs/matrix/block-diagram-link.svg`
- `img/section-diagram.png` ← `docs/matrix/section-diagram.svg`
- `img/one-input-system.png` ← `docs/matrix/one-input-system.svg`
- `img/letters.png` and `img/patterns-step2-scratch-97.png` ← `src/matrix/experiments/letters/`

The input window diagram (slide 8) is drawn inside `slides/window.html`.

## Fonts

The claude.ai deck uses the Layer 10 fonts, Domaine Display and Aribau Grotesk. They are licensed, so they
are not in the repo. The HTML and the PDF here fall back to Georgia and Arial, so line breaks differ a
little from the claude.ai version.

## Numbers

All chip figures are hand estimates (65 nm) or simulation results, not silicon measurements; the same
caveat is in the slides' speaker notes. The 400 MHz clock is a proposal, not decided.
