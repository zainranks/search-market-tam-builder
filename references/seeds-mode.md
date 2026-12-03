# Mode 1 — Seed workbook (`[Client]_TAM_Seed_Keywords.xlsx`)

The seed workbook is the input to everything else. The user runs it in Semrush (file mode), or `seed_plan.py` turns it into a DataForSEO query plan (live mode). The `Seed Keywords` headers are a contract with `seed_plan.py`, so keep the names exactly. Every count, roll-up and sizing cell is a formula over `Seed Keywords`. Only the yellow cells are typed values.

## Before writing seeds

1. **Read the client's live site:** homepage, pricing, product and module pages, verticals, blog. Write down what they sell, the editions, the price tiers and the verticals they claim. That page list becomes the Persona Map's "Existing page" column.
2. **Build the architecture first:** segments → clusters, then 15–25 personas, each mapped to a funnel stage and intent.
3. **List the sense traps of the market's head terms** before writing a single seed. Examples: job searches for role words, utility bills for "invoice", religious meanings, common words that are also competitor names, the brand name's other sense.

## Sheets, in order

### 1. README & Method

**Top block: live formulas over `Seed Keywords`.** It covers:
- total seeds (`COUNTA` of the seed column);
- seeds per priority (`COUNTIF` P0/P1);
- seeds per language;
- counts of clusters, segments and personas.

**Then numbered sections:**
1. Client and market: URL, Semrush database, languages, build date and the pages read.
2. What the business sells, read from the site, bullets.
3. Scope: how each seed counts in the TAM (the scope values below).
4. Semrush workflow, step by step:
   - P0 → P1 → P2, with P3 optional;
   - run the alt spellings too;
   - the modifier combinations rule;
   - competitor Positions exports;
   - where to put the exports.
5. Normalisation rule for the market's languages.
6. Sense traps: each trap, its example queries, and how the rules will treat it.
7. Caveats:
   - competitors still to confirm;
   - scope calls still open;
   - time-bound seeds (waves, years, regulations) to refresh;
   - defaults that are guesses.

### 2. Seed Keywords (autofilter, frozen header)

| Column | Content |
|---|---|
| ID | `<CLIENT>-0001` … |
| Side/Segment | `<letter> · <name>` (local-language name in brackets is fine) |
| Persona | `P01 · <persona>` |
| Funnel stage | `TOFU · Awareness` / `MOFU · Consideration` / `BOFU · Decision` … |
| Search intent | Commercial · Transactional · Informational · Navigational |
| Cluster | `<segment letter><n> · <name>`, e.g. `A1 · Core heads` |
| Seed keyword | the seed |
| Language | a name from `market.languages` |
| Match type | Phrase or Exact |
| Expansion axis | Head, Module, Vertical, Problem, Brand … |
| Priority (P0–P3) | P0 = must run first |
| Scope (TAM) | Core · Adjacent · Reported separately · Own Brand |
| Alt spelling (also run) | a spelling variant that is run as its own query (e.g. hamza or ta-marbuta forms) |
| Note | free text, used for sense traps and caveats |

Rules:
- Cover the whole funnel and every market language.
- Competitor-brand navigation is `Reported separately`. Client brand is `Own Brand`.

### 3. Modifiers

- **Top-right yellow inputs:**
  - Bulk batch size: the keyword-overview batch, e.g. 100.
  - Generate-in-code threshold: e.g. 300 combinations.
- **Left table:** Axis | Language | Modifier | Note. Every modifier per axis and language.
- **Right table, combination sizing:**
  - Columns: Combination | Language | Axis 1 | Axis 2 | Axis 3.
  - n1, n2 and n3 are `COUNTIFS` over the left table, and an empty axis counts as 1.
  - Combinations = n1×n2×n3.
  - Bulk batches = `ROUNDUP(combinations / batch size)`.
  - Recommendation: `IF(combinations > threshold, "Generate in code, then bulk overview", "Run as seeds")`.

### 4. Persona Map (one row per cluster)

**Columns:**
- Side/Segment, Cluster.
- Primary persona, Funnel stage, Search intent, Scope (TAM), Priority. These are cluster defaults.
- Seeds, `<lang>` seeds per language, and P0 seeds, all as live `COUNTIFS` on `Seed Keywords`.
- **Existing `<client domain>` page:** the URL that already serves the cluster, or blank. Blank means a page gap.

### 5. TAM Model (paste volumes into the yellow cells)

**Yellow assumptions, labelled PLACEHOLDERS:**
- capture share of in-scope volume, conservative / base / aggressive (e.g. 2% / 5% / 10%);
- visitor → lead (demo, trial, order) rate, applied to Core only.

**Roll-up formulas:**
- in-scope TAM;
- the Core part and the Adjacent part;
- competitor brand (reported separately);
- own brand (excluded);
- sessions (base);
- leads (base).

**Per-cluster table.** Its columns are:
- Side/Segment, Cluster, Scope, Priority.
- Seeds: `COUNTIFS` on `Seed Keywords`.
- Keywords exported and Monthly search volume: the yellow paste-in cells.
- In TAM?: `IF(OR(scope="Core", scope="Adjacent"), "Yes", "No")`.
- TAM volume: `IF(InTAM="Yes", N(volume), 0)`.
- Sessions for each scenario: TAM volume × the share.
- Leads (base): `IF(scope="Core", sessions × rate, 0)`.

This sheet is a pre-data sizing aid. Once exports exist, the Market Model replaces it with the CTR model.

## Gate before delivering

- Run `verify.py` on the seed workbook: LibreOffice recalc, then 0 error cells.
- Spot-check that README counts = row counts in `Seed Keywords`.
- Spot-check that Persona Map seed totals = the seed count.
- Run `dataforseo_fetch.py plan`, the free stage with no API call, so the headers parse, the languages match `tam_config.json` and the root/covered/exact split is sensible.
