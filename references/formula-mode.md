# Formula mode: the workbook standard

Every aggregate in the Market Model is a live formula over the Keyword Universe ("let the formula produce the number"). This holds at every size. The v2 rule, computed values above 20,000 rows, is retired: a client rejected a values-mode model because nothing in it could be traced or re-tagged. `build_deliverables.py` already builds the workbook this way. This page explains the design, so you can extend it without breaking it.

## Architecture

```
Codes ──────┐ (editable: segment → group, cluster codes)
Assumptions ┤ (yellow: CTR_BASIS, benchmark curve, opportunity weights, GSC_MONTHS)
            ▼
Keyword Universe  ← the only data store: one row per keyword
   value columns (grey headers) + per-row formula columns (green headers)
            ▼
Dashboard · Segmentation · Segment × Domain · Competitor Summary · Opportunities · entity sheets
   all SUMIFS / COUNTIFS / SUMPRODUCT over named ranges; findings = formula-built sentences
```

**Per-row formula columns** (green headers in the Keyword Universe):
- `In TAM`: relevance ∈ {Core, Adjacent} AND signal ∈ {Strong, Contextual}.
- `Outside-TAM reason`: the scope bucket.
- `Code` and `Group`: looked up from Codes.
- Client clicks: GSC ÷ `GSC_MONTHS`, or SV × CTR.
- Per-domain clicks: `SV * SUMIF(CTR_POS, rank, CTR_SEL)`.
- Best tracked rank, best competitor, leader and gap status.

Because classification feeds these columns, editing a relevance, signal or cluster cell, or a Codes mapping, flows through to every table.

## Named ranges

Formulas read like `=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_GROUP,$A12)`, never `'Keyword Universe'!$E$2:$E$104981`.

| Prefix | Covers | Example |
|---|---|---|
| `KU_*` | one per Universe column, sized to the data rows exactly | `KU_SV`, `KU_INTAM`, `KU_REASON`, `KU_VARIANT`, `KU_BESTTRACKED` |
| `RANK_*` | per-competitor rank columns in the Universe | `RANK_<competitor>` |
| `FLAG_1…FLAG_n` | yes/no modifier flags, in config order | `FLAG_1` |
| `CTR_POS`, `CTR_SEL`, `PAGE1_SEL`, `CTR_BASIS`, `GSC_MONTHS` | the CTR table, switch and GSC divisor on Assumptions | |
| `RK_*`, `GSC_*` | the Rankings Data and GSC Data sheets that feed the tool-implied and GSC curves | `RK_RATIO`, `GSC_CLICKS` |
| `MAP_*` | the Codes mapping | `MAP_SEG`, `MAP_LABEL`, `MAP_CODE` |

The layout lives in one module (`wb_names.py`). It is the only place a field maps to a column letter. Add new columns there and nowhere else.

## Patterns

- **Table row:** `SUMIFS(KU_SV, KU_INTAM,"Yes", KU_<dim>, $A{r})`, with counts from `COUNTIFS`. The same `metric` columns appear on every table: Keywords, TAM, % of TAM, local-language %, Captured, Capture rate, Not captured, Client clicks, Client % of TAM, Nobody ranking, Best competitor.
- **Deduplicated TAM:** add the criterion `KU_VARIANT,""`.
- **Whole-universe tables** (scope bucket, relevance, signal): use the `KU_REASON` criteria instead of `KU_INTAM`.
- **Curve medians:** `=IFERROR(MEDIAN(IF((RK_RANK>=lo)*(RK_RANK<=hi)*ISNUMBER(RK_RATIO),RK_RATIO)),0)`, written as an array formula. Google Sheets needs `ArrayFormula`, which openpyxl writes as a CSE array formula.
- **Totals rows:** `SUM` over the table body. Each total row is checked against the KPI cell it should equal.
- **Reconcile row on the Dashboard:** in-scope + outside buckets = universe, shown as `✓ reconciles` or `✗`.
- **Findings:** sentences built with `&` and `TEXT(cell,"#,##0")` / `TEXT(cell,"0.0%")` that reference KPI cells, so no typed-in number can go stale.

## Rules that keep it working

1. **Filter, never sort, the Keyword Universe.** The Opportunities sheet reads rows by stored row number (`INDEX(KU_x, n)`). Sorting the Universe silently re-points every opportunity row. Say so in a note on the sheet and in Methodology.
2. **Use LibreOffice-safe functions only:** SUMIFS, COUNTIFS, SUMIF, SUMPRODUCT, INDEX/MATCH, IFERROR, CHOOSE, MIN/MAX, TEXT, MEDIAN(IF()) as an array formula. Never XLOOKUP, FILTER, UNIQUE, LET or LAMBDA. They break the LibreOffice recalc and older Excel.
3. **Colour code.** Yellow fill marks an input cell. A green header marks a formula column. Every other header is grey. Explain the legend at the top of the Dashboard and in Methodology.
4. **Write with openpyxl in write-only mode** and set `fullCalcOnLoad`, so Excel and Sheets compute on open.
5. **Stay within the cell budget.** Google Sheets holds **10M cells** per spreadsheet. Before building, estimate the cell count (rows × columns per sheet). Keep cluster tabs in the separate Clusters file. If the budget is near, drop optional Universe columns before dropping formulas. *Precedent: 105k keywords × 17 competitors came to about 8.3M cells.*
6. **Store rates as fractions** with the `0.0%` format; counts use `#,##0`. Use column-level formats, not per-cell formats, on large sheets.

## Verification

LibreOffice may take too long to recalculate a full-size file headless. So `build_deliverables.py --limit 3000` builds a **twin**: the same code path, the same formulas and named ranges, cut to the first N Universe rows. Its `reconcile_TWIN_3000.json` is computed in Python on the same subset. Then:

```bash
python3 <skill>/scripts/verify.py output/<Client>_Search_Market_Model_TWIN_3000.xlsx data/reconcile_TWIN_3000.json
```

`verify.py` does four things:
- recalculates the file;
- scans every cell for `#REF! #NAME? #VALUE! #DIV/0! #N/A #NUM! #NULL!`;
- counts formulas and cells;
- compares the KPIs, groups, scenarios, domains and outside buckets with Python's numbers.

It exits non-zero on any error or mismatch, and delivery waits for exit 0. Run it on the full file as well whenever LibreOffice can finish it. Report the formula count, the error count and the number of reconcile checks.

## In Methodology

State the following:
- the model is in formula mode;
- which cells are inputs;
- re-tagging means editing the Universe cells or Codes, after which the workbook recalculates with no rebuild;
- filter, never sort;
- the cell count against the Google Sheets limit.
