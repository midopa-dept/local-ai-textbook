English · [한국어 전문 (Full Korean README)](README.ko.md)

# AI, Local AI (`local-ai-textbook`)

**A self-contained Korean textbook and lab kit for learning how to run, verify, and apply local LLMs on an air-gapped Windows PC.**

> **Language note:** The textbook (161-page PDF and chapter Markdown files) and lab materials are written in **Korean**. See [README.ko.md](README.ko.md) for full setup instructions and chapter links in Korean.

## What This Is

Written for security practitioners with little or no prior AI or programming background, this textbook starts from how a computer executes instructions and progresses through LLM generation, prompt and context engineering, Python batch automation, human review, tool calling, a local coding agent, and harness engineering. Hands-on reader exercises use a small local model (`Gemma 4 E2B` via `llama.cpp`) on a CPU-only, offline Windows PC (while Chapters 4 and 9 also quote four actual responses from `Gemma 4 E4B` for reading and comparison; see below).

The core goal is not learning a single app's buttons, but **knowing which technique fits which condition and verifying every AI output against primary evidence**.

## Contents

- **Complete PDF (161 pages, Korean):** [textbook/AI-로컬AI-교과서.pdf](textbook/AI-로컬AI-교과서.pdf) — includes cover, table of contents, SVG diagrams, "further reading" callouts, and appendices A–E.
- **Chapter Markdown (`textbook/`):**
  - **Part I — Computers & AI Fundamentals:** Ch. 1 Computers & Programs · Ch. 2 From Rule Programs to LLMs · Ch. 3 Running a Local LLM (`llama-server` + local Web UI)
  - **Part II — Delegating Work Judgment:** Ch. 4 Checking AI Output Against Source Evidence · Ch. 5 Prompt Engineering · Ch. 6 Context Engineering · Ch. 7 Valid Specs & Work State
  - **Part III — Batch Automation & Human Review:** Ch. 8 Python Batch Processing (`labs/batch-runner/`) · Ch. 9 Human Review (Accept / Edit / Hold)
  - **Part IV — Tool Calling, Agent & Harness:** Ch. 10 Tool Calling & Agent Loop · Ch. 11 Local Coding Agents (`tools/LOCAL_CODING_AGENT_v2`, LCA v2.1) · Ch. 12 Harness Engineering
  - **Part V — Applying AI in Security Work:** Ch. 13 Choosing Techniques by Condition · Appendices A–E
- **Lab Assets (`labs/`, `tools/`):**
  - `labs/ten-case-v1/learner/` — 10 synthetic vulnerability-remediation records (`V-01`–`V-10`, no real organization data) and `SPEC.md`
  - `labs/batch-runner/` — Python batch runner (`run_batch.py`)
  - `tools/make_webui.py`, `tools/webui/` — Minimal browser UI for `llama-server`
  - `tools/LOCAL_CODING_AGENT_v2/` — Offline local coding agent (`LCA v2.1`) with sample coding tasks

## Hands-On Setup & Quoted Model Runs (Summary)

Models, `llama.cpp` binaries, and Python installers are **not** bundled in this repository. Reader hands-on labs (including Chapters 3, 8, 11, and 12) target Windows 10+ (CPU-only, CMD without admin rights) with:
- Python 3.13 (`3.13.17`)
- `llama.cpp` `b11721` (`llama-b11721-bin-win-cpu-x64.zip`)
- `gemma-4-E2B-it-Q4_K_M.gguf` (Unsloth GGUF, SHA-256 `740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8`)

Separately, Chapters 4 and 9 quote four actual responses generated with `Gemma 4 E4B` (`gemma-4-E4B-it-Q4_K_M.gguf`) for reading/comparison only (not required for hands-on exercises; exact generation conditions for E4B vs. E2B runs are documented in Appendix C, `textbook/appendices.md`). Step-by-step Windows CMD walkthroughs and notes on `.dat` config files are in [README.ko.md](README.ko.md).

## License & Attributions

- Textbook prose, PDF, SVG figures, and lab tools: **[MIT License](LICENSE)**.
- Bundled PDF fonts (Nanum Myeongjo / Nanum Barun Gothic under SIL OFL 1.1; Consolas) and external dependencies (`Gemma`, `llama.cpp`, Unsloth GGUF) remain under their own respective licenses.
