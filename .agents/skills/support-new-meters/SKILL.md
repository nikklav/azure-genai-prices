---
name: support-new-meters
description: "Teach the parser new Azure meter names or products. Use when `coverage` or `refresh --strict` lists unclassified meters, when Azure ships a new model family or product, or when a model prices at $0, under a junk id, or at the wrong tier."
---

# Support new meters

Azure names meters tersely and changes its style between model generations. The parser in `src/azure_genai_prices/meters.py` tokenises a meter name, classifies each token against a vocabulary (deployment, mode, context tier, price kind, unit), and treats the leftovers as the model id. Read its module docstring first.

## 1. Get the real meter names

```bash
uv run azure-genai-prices refresh --strict --output /tmp/live.json
```

It takes several minutes; Azure rate-limits the pull and the fetcher waits it out. Exit status 2 means unclassified meters, listed on stderr. Use these names verbatim from here on.

A model that parses but lands under a junk id never shows up as a failure. Look for it with `uv run azure-genai-prices models --filter <text> -v` against the refreshed data (load it in Python with `load_items(json.load(open(path))["items"])`), or grep the JSON for the meter.

## 2. Decide what the meter is

- **Inference priced per token or per unit we model** → parse it (step 3).
- **Out of scope** (fine-tuning, hosting, provisioned throughput, video, realtime audio, per-hour or per-call services) → add a marker to `_NON_TOKEN_MARKERS` with a comment saying why. A marker is a substring of the lowercased meter name, so make it specific enough not to swallow an inference meter: check it against every meter in the live list.
- **A new product name** → add it to `DEFAULT_PRODUCTS`. The fetch filters with `contains(productName, …)`, so `"Azure OpenAI"` already covers `"Azure OpenAI GPT6"`; only a product with a different stem needs adding. If its meters name models without the vendor, add a `_ProductRules` entry in `_PRODUCT_RULES` (prefix, aliases, product-only tokens).

## 3. Change the narrowest thing

In order of preference:

1. A new spelling of a known concept → add it to the matching vocabulary set (`_DEPLOYMENT_TOKENS`, `_MODE_TOKENS`, `_CONTEXT_TOKENS`, `_INPUT_TOKENS`, `_CACHED_TOKENS`, …) or `_PHRASE_FIXUPS`.
2. A leftover that should become a different id → `_MODEL_ALIASES`, or the product's `aliases` when only that product uses it.
3. Product-specific behaviour → `_ProductRules`. Never a global token that only makes sense for one vendor (short tokens such as `l` or `fl` collide).

Never add a regex per meter name, and never map a meter onto another meter's key: when two meters collide on one key, the one with the newer effective date silently replaces the other.

## 4. Test with verbatim names

- Parser cases go in `tests/test_meters.py` or `tests/test_new_meters.py` as `parse_meter_name(name, product)` parametrised cases: model id, kind, deployment, mode, context.
- A new pricing behaviour (new `PriceKind`, new `Usage` field) gets a `calc_price` test with a hand-built catalog via `load_items` (see `_row` in `tests/test_new_meters.py`).
- Each new test must fail before the change.

## 5. Finish

- `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`.
- Re-run the strict refresh: zero unclassified, and the parsed count did not drop.
- Refresh the bundled snapshot with the `refresh-snapshot` skill if the new meters should ship.
- README: new model families, units or `Usage` fields go in the relevant section; CHANGELOG line under Unreleased (`update-docs` skill).
