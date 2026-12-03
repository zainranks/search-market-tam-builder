# Coverage audit: "competitor X has 5,000 keywords, you have 900"

Use this when the user compares a competitor's keyword count in a tool (Semrush, Ahrefs, Similarweb) with the model, or asks whether the universe covers the whole market. **Measure before concluding.** A first answer of "we missed keywords" or "we're complete" is a guess either way.

## Steps

1. **Say which count the model shows.** The Competitor Summary carries the funnel for each domain:

   all ranked keywords pulled → in universe → **in TAM**, then out of scope by bucket (own brand, out of catalogue, irrelevant, ambiguous, unmatched).

   The "900" is usually the in-TAM figure. The tool's "5,000" is everything the domain ranks for: brand terms, other products, careers pages, and its blog's off-topic posts.

2. **Rows are not keywords.** A Positions export has one row per keyword × URL × SERP feature. Count the rows by `Position Type`: Organic, AI overview, Image pack, People also ask, Knowledge panel, and so on. Keep only Organic. Normalise, then count the **unique** keywords. `semrush_gap.py` prints both counts.

   SERP-feature rows (AI overview, image pack, PAA, and so on) are **not** organic positions, and they never feed capture. Report them on a separate line with their count and unique keywords. Keywords that appear **only** as feature rows, with no Organic row, are listed as "feature-only" with their SV. That way the user's tool total reconciles line by line: Organic unique + feature-only + duplicate rows = export rows.

3. **Pull completeness.** In live mode, run `coverage_check.py`. Pulled rows must equal the API's `total_count` for each domain. Any `INCOMPLETE` line means a re-pull, and it must happen before you say anything about coverage. For multi-product domains, check the URL filter in the config: a filter that is too tight drops real keywords.

4. **Overlap and classification:**

   ```bash
   python3 <skill>/scripts/semrush_gap.py inputs/exports/<competitor>-organic.Positions-*.xlsx "<Competitor name>"
   ```

   The script reports export unique keywords → in universe (by scope bucket) → missing. It then **classifies the missing keywords with the current rules** and writes `data/semrush_gap_<name>.csv` with the would-be scope of each one. A missing keyword adds to the market only if it would enter the TAM.

5. **Eyeball the would-enter list.** Sort it by volume and read the top 50 or so. Two failure types recur:
   - **False positives.** A rule matches a phrase used in another context. *Precedent: school-curriculum questions about "spreadsheet programs" matched an accounting-software rule.* Fix the rule, and re-run the classification before you count.
   - **Borderline single-word terms** of the trade ("debit", "account statement", "invoice"). These are scope decisions. Ask the user; do not decide silently.

   Then read the top unmatched keywords too (`coverage_check.py data/semrush_gap_<name>.csv`). Missing rules show up there.

6. **Report.** Give these numbers:
   - **coverage % by volume**: in-TAM SV already in the universe ÷ (that SV + the SV of genuine would-enter keywords);
   - the **genuine missing in-scope keywords**: count, SV, and % of TAM;
   - the cause: vendor database differences, database depth, seed reach, a pull cap, or a filter.

   Then offer the next step:
   - in file mode, ingesting the other competitors' exports, which costs nothing;
   - in live mode, a targeted pull, with a cost estimate first.

   **Ask before adding a new source.** Mixing sources changes the model's basis.

7. **Methodology.** Add a coverage statement for each source and say that the TAM is a floor.

*Precedent: the competitor's "5,000+ keywords" in Semrush were rows across SERP-feature types. The model held 908 of its keywords in TAM. Coverage was about 88% by volume. 72 genuinely missing in-scope keywords made up 21,750 SV, about 1.9% of TAM. That was a footnote, not a rebuild.*

## What changes in the deliverables

- Competitor Summary: the per-domain funnel columns (all ranked → in universe → in TAM → out of scope).
- Methodology: coverage per source, the export composition by Position Type, and the date of each pull or export.
- Rules: the precedence order records every false positive and borderline call found here.
