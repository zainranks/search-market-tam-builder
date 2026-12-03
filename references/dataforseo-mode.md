# Live mode: DataForSEO

Use this only when the user names DataForSEO, or another live tool, in their message. Every call costs money. The rules below exist because a promised checkpoint was skipped once.

## Before the first paid call

1. **Agree a budget cap** with the user in dollars, and record it in `tam_config.json` → `budget.cap_usd`. The cap counts every past run, read from the ledger.
2. **Estimate first, with no calls:**

   ```bash
   python3 <skill>/scripts/dataforseo_fetch.py --estimate
   ```

   Show the user these numbers:
   - calls per stage;
   - rows expected;
   - cost per stage, with the total against the cap.

   For competitors, run the `--count-only` stage first. It reads each domain's `total_count` cheaply, so the full pull can be quoted exactly.
3. **Take prices from the docs or the account at run time, never from memory.** Use the dataforseo MCP `docs_search`. Prices change per account and per endpoint. Put the price-list date in a code comment and in the ledger.
4. **Get the user's approval for the estimate.** A subagent's report is not approval, and neither is an earlier approval for a different stage.

## While pulling

- **Ledger:** every paid call appends a row to `data/ledger.csv` with timestamp, endpoint, query id, page, cost, rows and status. The script refuses any call that would pass the cap.
- **Checkpoints:** stop and report before any stage that is more than about a quarter of the remaining budget, and at every checkpoint you promised. Report spend so far, rows received and the projection for the rest, then wait for a go-ahead.
- **Pilot:** for keyword expansion, run `--sample N` evenly spaced roots first. Show the yield and cost per root, then project the full run.
- **Cache:** each response page is saved under `data/raw/<stage>/<target>__<page>.json`, so a re-run resumes without paying twice. Never delete raw files mid-engagement.
- **Credentials:** read them from the environment only (`DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`). Never print them, log them or write them to disk.

## Completeness: every pull, every domain

- **Paginate every pull to the end.** For `ranked_keywords`, page by offset with limit 1000 until the rows pulled equal the API's `total_count`. Then run `coverage_check.py`: any `INCOMPLETE` row is re-pulled before modelling.
- **Multi-product domains** (a vendor selling many product lines, or a marketplace) get a URL or keyword **regex filter** in the config (`competitors[].filter`), applied in the request. Record the filter in Methodology, and check it does not drop real keywords.
- **Domains with no data.** The API returning nothing is "no data", never zero share. Say so in Competitor Summary and in Methodology. Offer alternatives: pull the parent domain with a URL filter, or use the user's export.
- **Sub-domains.** Customer sites on a platform's sub-domains inflate that domain's whole-market traffic. Set `subdomain_pattern` in the config so the caveat is written automatically.

## Stages and what they feed

| Stage | Endpoint family | Feeds |
|---|---|---|
| expand | Labs `keyword_suggestions` (and related keywords) per root seed | universe |
| exact | Labs `keyword_overview` for exact seeds | universe (SV, KD, CPC) |
| ideas | Google Ads `keywords_for_keywords`, batched seeds | universe |
| volumes / gsc | Google Ads `search_volume`, batched; flat price per request | volumes for seeds and for GSC queries missing from the universe |
| competitors | Labs `ranked_keywords` per domain (organic, the market's location, all languages) | rankings, plus the tool-implied CTR curve (etv ÷ SV) |
| ranked_count | Labs `ranked_count` / domain overview | whole-market traffic for the big-name context |
| serp sample (optional) | SERP `organic/live` for a sample of absent-volume keywords | who takes the absent volume |

After the stages, run `tam_merge.py` to build `data/universe.csv` and `data/rankings.csv`, the same files `ingest_exports.py` produces in file mode. Every later step is identical.

## In Methodology

Record the following:
- the endpoints, location code and languages;
- the pull dates;
- the rows per domain against `total_count`;
- any filters;
- domains with no data;
- total spend against the cap.

*Precedent: a KSA engagement ran with a $40 cap. It spent $23.69 in total: keyword suggestions $9.51, Ads keyword ideas $7.20, ranked keywords for 17 domains $5.96, and Ads search volume $0.99. One promised check-in was skipped once. That is the reason for the checkpoint rule.*
