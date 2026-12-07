---
name: refresh-snapshot
description: "Refresh the bundled price snapshot (src/azure_genai_prices/data/snapshot.json) from Azure's live retail price API. Use when asked to update prices, before a release, or after Azure's monthly repricing."
---

# Refresh the bundled snapshot

The snapshot is what a fresh install prices with, offline. It must parse with zero failures; `tests/test_store.py` asserts that and checks a few families are present.

Azure changes these prices only on the first of a month, so one refresh a month, after the first, is enough.

## Steps

1. Pull into a temporary file first, never straight over the bundled one:

   ```bash
   uv run azure-genai-prices refresh --strict --output /tmp/live.json
   ```

   Several minutes. Rate-limit (429) and timeout warnings are normal; the fetcher retries. Exit 1 with `error:` means the API kept failing: wait and retry later. Exit 2 means unclassified meters: fix them first with the `support-new-meters` skill.

2. Compare with the bundled snapshot before replacing it:

   ```bash
   uv run python - <<'PY'
   import json
   old = json.load(open("src/azure_genai_prices/data/snapshot.json"))["items"]
   new = json.load(open("/tmp/live.json"))["items"]
   key = lambda r: (r["productName"], r["meterName"], r["effectiveStartDate"], r["retailPrice"])
   print(len(old), "->", len(new), "rows;", len(set(map(key, new)) - set(map(key, old))), "new or changed")
   PY
   ```

   A large drop in rows means a partial pull or a product Azure renamed: investigate, do not ship it.

3. Replace and test:

   ```bash
   cp /tmp/live.json src/azure_genai_prices/data/snapshot.json
   uv run azure-genai-prices coverage
   uv run pytest -q
   ```

   Tests that assert exact prices pin their own fixed catalogs, so a repricing should not break them. If one breaks, it read the bundled snapshot: make it build its own catalog rather than updating the expected number.

4. CHANGELOG: `- Bundled snapshot refreshed.` under Unreleased. Commit the snapshot on its own (`chore: refresh the bundled price snapshot`) unless it belongs to a parser change.
