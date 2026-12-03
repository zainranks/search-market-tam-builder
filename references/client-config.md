# Client layer: tam_config.json and rules/

The scripts are the same for every client. Everything niche-specific lives in the client's project folder:

```
<project>/
  tam_config.json      ← this page
  rules/tam_rules.py   ← classification rules (entry module, fixed name) + the rule modules it imports
  inputs/gsc/          ← Search Console export(s)
  inputs/exports/      ← Semrush / Ahrefs keyword and Organic Positions exports (file mode)
  data/                ← pipeline files (universe.csv, rankings.csv, classified.csv, model.csv, reconcile*.json, raw/, ledger.csv)
  output/              ← the three deliverables (+ the _TWIN_N model)
```

`python3 <skill>/scripts/init_project.py <dir> [--force]` creates this skeleton from `scripts/templates/` (refuses to overwrite existing files without `--force`). `python3 <skill>/scripts/tam_config.py --check` validates the config and lists **every** problem at once: missing fields, bad regexes, duplicate codes, sheet names over 31 characters, reserved entity keys.

Every script finds the project in this order: `--project DIR`, then `$TAM_PROJECT`, then the current directory. Every script also takes `--data DIR` and `--out DIR`, so a test run never overwrites a project.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `client.name` / `slug` / `domain` | str | Display name. The slug goes into file names (derived from the name if omitted). The domain is the client's own site in rankings. |
| `market.country` / `short` | str | Used in labels, e.g. "All-`short` organic traffic" |
| `market.location_code` | int \| null | DataForSEO location (live mode only) |
| `market.languages[]` | `{code, name, script}` | e.g. `{"code":"ar","name":"Arabic","script":"Arabic"}`. The script drives the local-language % column. |
| `market.data_source` / `volume_label` | str | Named in Methodology ("Semrush", "DataForSEO") |
| `client_clicks.gsc_file` | path \| null | Relative to the project. Null means the client is modelled like a competitor, which must be said everywhere. |
| `client_clicks.months` | int | GSC divisor: months in the export |
| `client_clicks.brand_terms[]` | str | Own-brand tokens. They are excluded from the GSC CTR curve and the tool-implied curve. |
| `competitors[]` | `{name, target, pool, confirmed?, filter?, subdomain_pattern?}` | `target` is the domain. `pool` groups site types. `filter` is a URL/keyword regex for multi-product domains. `subdomain_pattern` adds the hosted-customer-sites caveat. `confirmed:false` marks the competitor "pending client confirmation". |
| `groups[]` | `{code, name, local_name, segments, holds}` | `code` is 1–6 capitals. `segments` is a **string of segment letters** (e.g. `"AC"`): each segment's name starts with its letter ("A Accounting software"). `holds` is a one-line description shown on the Codes sheet. |
| `flags` | `{label: regex}` | Yes/no modifiers (price, free, trial, a regulation, a qualifier). Each becomes `FLAG_*`, a Universe column and a row in the flags table. |
| `entities[]` | `{key, header, title, sheet, heading, note, values:[[canonical, regex], …]}` | Entity spine (cities, brands, models). List the longest names first; the first match wins. Each entity gets a Universe column and its own sheet. `key` must not be a reserved model field. |
| `group_entity_sheet` | `{group, sheet, heading, note, label}` \| null | One extra sheet that breaks a single group down by cluster (e.g. industry verticals) |
| `rules_dir` | str | Default `"rules"` |
| `variants` | `{acronyms:[[short,long]], fold:{from:to}, filler:[…]}` | Close-variant dedup: expand acronyms, fold spellings, drop filler words before comparing token sets |
| `ctr` | `{benchmark:[13 floats], min_sv}` | Editable benchmark curve for positions 1–10, 11–20, 21–50 and 51–100. `min_sv` (default 100) is the volume floor for the tool-implied curve. |
| `audit` | `{catalogue_token, suspect_patterns:{label: regex}}` | `catalogue_token` is the regex `audit.py` uses to find unmatched keywords that look in-catalogue. `suspect_patterns` are known false-positive families (e.g. school-curriculum questions) that `coverage_check.py` counts in the TAM. |
| `text.outside_examples` | str | Who takes the clicks that are not captured, e.g. "government portals, marketplaces, forums, YouTube". It goes into the decomposition finding. |
| `text.big_name` | str | The competitor named in the big-name finding (usually the one with the largest whole-market traffic ÷ TAM clicks) |
| `text.outside_notes` | `{bucket: note}` | Notes for the Dashboard "outside" block: Own brand, Competitor brand, Out of catalogue, Irrelevant, Unmatched |
| `text.notes` | `{section: [lines]}` | Extra lines appended to Methodology sections: `sources`, `definitions`, `classification`, `ctr`, `build`, `caveats`. Niche caveats go here. |
| `budget.cap_usd` | float | Live-mode spend cap across all runs (read from `data/ledger.csv`) |
| `seeds.file` / `sheet` | path / str | Mode 1 seed workbook, read by the live-mode expansion |
| `unmatched` | `{segment, cluster}` \| null | Labels for rows no rule matches |

Fixed sheet names (Dashboard, Codes, Assumptions, Segmentation, Segment × Domain, Competitor Summary, Opportunities, Competitor Brand Demand, Keyword Universe, Rankings Data, GSC Data, Methodology) cannot be reused as entity sheet names.

## Rules module

`rules/tam_rules.py` is the entry. The rules folder is on `sys.path`, so it imports the client's rule modules statically and lists them in precedence order:

```python
from r1_brand import RULES as R1
from r2_core import RULES as R2
MODULES = [("r1_brand", R1), ("r2_core", R2)]      # or a single RULES = [...]
```

A rule is a dict:

```python
{"id": "C-VITD-01", "tier": 20,                     # lower tier wins; ties → earlier module, then earlier position
 "all": [r"فيتامين د|vitamin d\b"],                # every regex must match the normalised keyword
 "any": [r"حبوب|اقراص|سعر|tablets?|price"],        # at least one must match (optional)
 "none": [r"نقص|deficiency"],                            # no regex may match (optional)
 "segment": "B Vitamins & supplements", "cluster": "B2 Vitamin D", "subcluster": "Vitamin D tablets",
 "relevance": "Core",          # Core | Adjacent | Competitor brand | Own brand | Out of catalogue | Irrelevant
 "signal": "Strong",           # Strong | Contextual | Ambiguous | Other sense
 "funnel": "BOFU",             # TOFU | MOFU | BOFU | Navigational
 "entity": ""}                 # optional
```

Recommended tier bands:
- 0–9: own brand and competitor brands.
- 10–19: hard exclusions (other senses, jobs, irrelevant).
- 20–59: core and adjacent product rules, the most specific first.
- 60–89: broad contextual rules.
- 90+: ambiguous catch-alls for the head term.

Record the band order in Methodology (`text.notes.classification`).

**Cluster codes come from the cluster name.** The first token is the cluster code (`"B2 Vitamin D"` → `B2`), and the Universe's Code column becomes `GROUP-B2`. Keep the first tokens unique.

Workflow for writing rules:
1. Draft them from the seeds and intake.
2. Run `classify.py run`, `classify.py unmatched 60` and `audit.py`.
3. Use `classify.py rule <ID>` to see what a rule wins and what it loses.
4. Fix and repeat until the top unmatched rows and the top rows of each bucket read correctly.

`scripts/templates/rules/` (`tam_rules.py` + `r1_example.py`, a UAE online-pharmacy rule set) is a worked example in a neutral niche; `init_project.py <dir> [--force]` copies it with `scripts/templates/tam_config.example.json`.

## Pipeline commands

| Step | File mode | Live mode |
|---|---|---|
| Project | `init_project.py <dir>` · `tam_config.py --check` | same |
| Data | `ingest_exports.py` | `dataforseo_fetch.py --estimate` → approval → stages → `tam_merge.py` |
| Classify | `classify.py run --write` · `classify.py unmatched` · `audit.py` | same |
| Model | `tam_model.py` | same |
| Build | `build_deliverables.py` · `build_deliverables.py --limit 3000` (twin) | same |
| Verify | `verify.py output/<Slug>_Search_Market_Model_TWIN_3000.xlsx data/reconcile_TWIN_3000.json` | same, plus `coverage_check.py` |
| Coverage challenge | `semrush_gap.py <export> "<Competitor>"` · `coverage_check.py data/semrush_gap_<name>.csv` | same |

## Tests of the machine

- **Self-test:** `python3 -m pytest <skill>/scripts/tests`. It runs unit tests (normalisation, CTR bands, rule precedence, variants, config validation) and an end-to-end build of a synthetic fixture project in a different niche, through `verify.py` with 0 formula errors and reconcile passing. If LibreOffice is missing, the end-to-end test is skipped with a stated reason.
- **Regression:** before changing the machine, build an existing client project into a scratch folder (`--data /tmp/x/data --out /tmp/x/output`). Its `model.csv` and `reconcile.json` must equal the project's.
