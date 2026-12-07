---
name: review-change
description: "Review an azure-genai-prices diff, branch or pull request for defects. Use when asked to review code or a PR, before committing, or when another agent reports work as finished."
---

# Review a change

## Method

1. Read the whole diff, then the code around each hunk; judge a hunk against its callers.
2. Assume it is wrong. For each behaviour change, write a concrete failure scenario (this meter name or this `Usage` → this wrong price, crash or silent $0) and check it against the code; run it when cheap (`parse_meter_name("…", "<product>")`, `calc_price(...)`).
3. Report findings ranked by severity with file, line, scenario and fix. Skip style the linters own.
4. Reviewing another agent's work: read the diff and re-run the tests yourself; do not take the summary's word.

## Checklist

**Pricing correctness**
- No path returns $0 or a neighbour's price where it should raise `PriceNotFound`, `ModelNotFound` or `AmbiguousRegionPrice`.
- No price derived by multiplying another (Data Zone, Batch, Priority, Flex, long context all come from their own meters).
- `Usage` semantics hold: cached reads are a subset of `input_tokens`; reasoning tokens are inside `output_tokens`; image text and image tokens are not double-counted.
- Long context: the whole request bills on the long-context meters once the prompt crosses the threshold.
- Decimal arithmetic throughout; no float in a price.

**Parser**
- A new token or marker was checked against every meter in a live pull, not only the target meter: short tokens and substrings collide (`fl`, `l`, `ft`, `img`).
- Two meters cannot now share one `MeterKey`; if they do, the newer effective date silently wins.
- A product-specific rule lives in `_PRODUCT_RULES`, not in the global vocabulary.
- The bundled snapshot still parses with zero failures and the parsed count did not drop (`uv run azure-genai-prices coverage`).

**Fetch and store**
- Retries cover 429, 5xx and transport errors and give up after `MAX_RETRIES`; a 4xx fails fast.
- A failed refresh never replaces a loaded table with an empty or partial one.
- Redis helpers log and fall back instead of raising.

**Public surface**
- Names exported from `__init__.py`, CLI commands and flags, and Redis keys are unchanged, or the change is called out as breaking in the CHANGELOG.
- README examples still run against the change.

**Tests**
- Meter names are verbatim from the price list; each new test fails without the fix; no test touches the network; exact-price tests use their own catalog, not the bundled snapshot.

**Hygiene**
- Comments explain the Azure quirk behind the code and describe the current state.
- No secrets or non-public data; this repository is public.
