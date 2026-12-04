# Install

Requirements: [REQUIREMENTS.md](REQUIREMENTS.md).

To reprint the paper's tables from the shipped data, nothing is installed: clone the repository and run the scripts
([README, Check the paper's tables](README.md#check-the-papers-tables)).

To run SWE-Fuzz:

```bash
python3.12 -m pip install -e .   # editable: the package reads targets/, prompts/, docker/
export SWEFUZZ_CODEX_SRC=<dir>   # Sol, Luna: the unpacked Codex CLI 0.162.1 release (bin/codex, codex-path/rg, ...)
swefuzz setup env                # the pinned CPython, the image and the agent CLIs
swefuzz doctor
```

Without `SWEFUZZ_CODEX_SRC`, install Codex CLI later with `agents/install.sh codex <dir>`. Grok Build:
`agents/install.sh grok` fetches the pinned release binary, or set `SWEFUZZ_GROK_SRC=<file>` before
`swefuzz setup env` to install a downloaded copy.
