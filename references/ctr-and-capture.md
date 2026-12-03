# CTR model, capture and the headline

Read this before you write a Dashboard, a KPI block or a findings sentence.

## Why clicks are SV × CTR, not the tool's traffic column

Competitor clicks are `search volume × CTR(position band)`, with one curve applied to every domain. There are three reasons:

1. **One assumption for all domains.** Every domain is priced on the same curve. A tool's per-domain traffic estimate hides its curve and its caps.
2. **The curve is visible and switchable.** The client can see the assumption that drives the result and change it.
3. **The ceiling becomes explicit.** With the curve on the sheet, the click pool on page 1 is a number the reader can see.

The tool's own traffic (DataForSEO `etv`, Semrush `Traffic`) stays in the workbook as context: the Rankings sheet, and whole-market traffic on the Competitor Summary.

## Position bands and the three curves

There are 13 bands: positions 1 to 10 one by one, then 11–20, 21–50 and 51–100. A ranking beyond 100, or no ranking, scores 0.

| # | Basis | How it is computed | Notes |
|---|---|---|---|
| 1 | **Tool-implied** (default) | Median of (tool traffic ÷ SV) per band, over ranking rows of non-brand keywords with SV ≥ 100 | This is the tool's own traffic model for this market. Small volumes are bucketed by Google Ads, so their ratios are noise. |
| 2 | **Client Search Console** | Σ clicks ÷ Σ impressions per band of rounded average position, for non-brand queries | Report the impressions behind each band. Thin bands are unreliable. |
| 3 | **Benchmark (editable)** | Typed from public organic-CTR studies | An assumption, not data. Yellow input cells. |

On the Assumptions sheet, `CTR_BASIS` (yellow: 1, 2 or 3) feeds `CHOOSE()` into `CTR_SEL`. Every capture formula reads `CTR_SEL`, so switching the basis re-prices the whole workbook. Curves 1 and 2 are recomputed by formula from the Rankings and GSC sheets. Python computes the same values so that `reconcile.json` matches the default basis.

The **scenario table** on the Dashboard shows captured clicks, capture rate and share of the page-1 pool under all three curves side by side. That keeps the reader from mistaking the choice of curve for the finding.

*Precedent: KSA accounting software, tool-implied curve. Position 1 was 6.8%, and Σ top-10 was 17.1%. On the benchmark, Σ top-10 is about 86%. That spread is why the curve must be visible and switchable.*

## Client clicks

- **GSC exists.** Use GSC clicks per query, as a monthly average (divided by the number of months in the export).
- **No GSC for a keyword.** If the client ranks for that keyword in the tool, use the client's position × curve, and record it in `client source`.
- **Mixed sources.** Never mix GSC actuals and curve estimates without saying so. Client share against competitors then compares unlike bases; state that in Methodology.

## Definitions

| KPI | Formula | Meaning |
|---|---|---|
| TAM | Σ SV, in scope | Monthly searches. Searches are not clicks. |
| Deduplicated TAM | Σ SV over rows where `variant = ""` | Close variants counted once |
| Captured clicks | Σ over tracked domains of SV × CTR(rank), with the client from GSC | What the tracked set takes |
| Capture rate | Captured ÷ TAM | Small by construction, because CTR < 1 |
| **Page-1 click pool** | TAM × PAGE1_SEL (Σ CTR, positions 1–10, selected curve) | The most a full page 1 can deliver |
| **Share of page-1 pool** | Captured ÷ pool | The realistic capture measure |
| **Page-1 presence** | Σ SV where best tracked rank ≤ 10, ÷ TAM | How much demand the set is on page 1 for |
| **Absent** | Σ SV where no tracked domain ranks, ÷ TAM | Demand the set does not appear on at all |
| **Not captured by tracked domains** | TAM − captured, and its % | Clicks that go to other sites, to ads, or nowhere |
| Market share | Domain captured ÷ TAM, and ÷ all captured | Report both |

### Banned labels

Never use "Unclaimed", "open gap", "available demand" or "white space" as a label for TAM − captured or for absent volume.

- **Absent volume** is clicks going to sites outside the tracked set: government portals, marketplaces, publishers, forums, video. It is not demand nobody serves.
- **When it may be called an opportunity:** only after a SERP sample shows who wins it and that they can be beaten.
- **Where opportunity language belongs:** only in the scored Opportunities sheet.

## Dashboard KPI block — the recipe

Each row is a label, a formula cell and a one-line note. They come in this order:

1. TAM (gross) · Deduplicated TAM · Keywords in TAM
2. Captured clicks (selected curve name shown) · Capture rate
3. Page-1 click pool · **Share of page-1 pool**
4. Page-1 presence · Absent
5. Not captured by tracked domains · Not captured %
6. Client clicks · Client % of TAM · Client % of captured
7. Leader (best-placed domain) and its clicks
8. Ambiguous volume (outside TAM, for review)

### When Not captured % > 90%

The findings block **must** open with a decomposition sentence. Each of its parts is a formula over KPI cells:

> On the [curve] curve the tracked domains capture [capture rate] of TAM. Even a page-1 ranking on every keyword would capture only [PAGE1_SEL] of searches, so their real share is [share of pool] of the page-1 pool. They are on page 1 for [presence] of demand and absent from [absent]. Those searches click other sites ([outside_examples]), ads, or nothing. They are not open demand.

### Big-name context

The Competitor Summary carries each domain's **whole-market organic traffic** next to its **TAM clicks**:
- **Live mode:** DataForSEO Labs `ranked_count` / domain overview `etv`.
- **File mode:** the Semrush domain overview, if the user supplies it.

The findings name the domain with the largest traffic ÷ TAM-clicks ratio, to show that big names are small in this market. The point is that domain's own ratio. Do not set the client's clicks as a percentage of the big name's TAM clicks: that number means nothing to anyone. When a domain hosts customer sites on sub-domains (SaaS platforms, store builders), add the caveat that its traffic includes them.

*Precedent: a global ERP brand had 66,463 whole-market visits but 487 TAM clicks. A local SaaS had 216,050 against 4,167. A client called the earlier "99% unclaimed" headline illogical. The rebuilt headline shows the same data as 1.05% capture, 6.1% of the page-1 pool, 41% page-1 presence and 34% absent.*
