# search-market-tam-builder

A Claude Code skill that builds a search-demand TAM, competitor share and keyword-gap model for any client, niche, market or language. The output is a formula-driven Excel / Google Sheets workbook that gets verified before delivery.

- `SKILL.md`: the operating instructions Claude follows.
- `references/`: seed workbook, formula mode, CTR and capture, coverage audit, DataForSEO live mode, client config.
- `scripts/`: the generic machine, which is the same for every client. It covers ingestion, classification, the CTR model, the workbook builder, `verify.py` and the coverage tools.
- Per client: a `tam_config.json` and a `rules/` folder in the client's project, never in this repo.

## Install

```bash
git clone https://github.com/zainranks/search-market-tam-builder.git ~/.claude/skills/search-market-tam-builder
```

Requires Python 3.9+ with `openpyxl` (and `pytest` for the self-test). `verify.py` and the end-to-end test also need LibreOffice.

## New client

```bash
python3 ~/.claude/skills/search-market-tam-builder/scripts/init_project.py <project-dir>
cd <project-dir> && python3 ~/.claude/skills/search-market-tam-builder/scripts/tam_config.py --check
```

## Self-test

```bash
cd /tmp && python3 -m pytest ~/.claude/skills/search-market-tam-builder/scripts/tests -q
```

It runs unit tests and an end-to-end build of a synthetic fixture project, through `verify.py` with 0 formula errors and reconcile passing.
