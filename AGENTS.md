# AGENTS.md

`azure-genai-prices` is a small, dependency-light Python library and CLI that prices Azure AI Foundry / Azure OpenAI usage from Azure's public retail price list, per deployment tier (Global, Data Zone, Regional), billing mode and region. This file holds the rules for every task. Procedures live in skills; user-facing behaviour is documented in `README.md`.

## Where knowledge lives

- **`README.md`** is the user documentation and the contract: every public name, CLI flag and pricing rule it describes is behaviour that must keep working.
- **`CHANGELOG.md`** (Keep a Changelog): every user-visible change gets a line under `## [Unreleased]`.
- **Skills: `.agents/skills/<name>/SKILL.md`**, linked from `.claude/skills/`. Load the matching skill before starting such a task. Index: `.agents/README.md`.

## Layout

| Path | Holds |
|---|---|
| `src/azure_genai_prices/types.py` | Public enums and dataclasses (`DeploymentType`, `BillingMode`, `ContextTier`, `PriceKind`, `Usage`, `Price`, `Meter`) and the exceptions |
| `src/azure_genai_prices/meters.py` | The meter-name parser: tokenise, classify each token against a vocabulary, leftovers are the model id. `DEFAULT_PRODUCTS`, per-product rules, aliases, skip markers |
| `src/azure_genai_prices/fetch.py` | Paged fetch from `prices.azure.com`, with retries on 429, 5xx and transport errors |
| `src/azure_genai_prices/store.py` | The in-process price table, the bundled snapshot, optional Redis sync |
| `src/azure_genai_prices/calc.py` | `calc_price`, `rate_card`, region and context-tier resolution |
| `src/azure_genai_prices/cli.py` | `azure-genai-prices refresh / price / models / coverage` |
| `src/azure_genai_prices/data/snapshot.json` | The bundled price list (~2 MB, generated). Never edit by hand; grep it, do not read it whole |
| `tests/` | pytest; no network. Integration tests pin a fixed price list so a repricing does not break them |

## Commands

```bash
uv sync --all-extras          # set up .venv
uv run pytest -q              # full suite, a few seconds, no network
uv run ruff check .
uv run ruff format --check .
uv run azure-genai-prices coverage           # parse report of the bundled snapshot
uv run azure-genai-prices refresh --strict   # live pull; several minutes; exit 2 on unclassified meters
```

CI runs lint, format check and tests on every supported Python version (`.github/workflows/ci.yml`).

## Rules

- **Never price silently at $0.** A meter the parser cannot classify is reported as a failure, never dropped; a price that does not exist raises (`PriceNotFound`, `ModelNotFound`); a price that differs by region raises `AmbiguousRegionPrice` unless a region is given. Keep these guarantees in every change.
- **Never derive a price by multiplying another one.** Data Zone, Batch, Priority, Flex and long-context rates come from their own published meters.
- **Meter names in tests are copied verbatim from the retail price list.** Do not invent plausible-looking ones.
- **The bundled snapshot must parse with zero failures**; `tests/test_store.py` asserts it. Refresh it only with the `refresh-snapshot` skill.
- **Tests never hit the network.** Fake the HTTP client as `tests/test_fetch.py` does.
- **Public API is what `__init__.py` exports plus the CLI.** Removing or renaming either is a breaking change: changelog entry and a version bump that says so.
- Runtime dependencies stay at `httpx` (and `redis` as an extra). Ask before adding one.
- Python 3.11+ (`requires-python`); `from __future__ import annotations`; one import per line (ruff isort `force-single-line`); line length 100.
- Comments say why the code is the way it is, usually because of a quirk in Azure's data. Keep that habit: the next reader cannot see the price list.
- Write the current state in docs and comments; history belongs in commit messages and the changelog.
- This is a public repository: no credentials, private hostnames, customer names, invoices or other non-public data in code, tests, docs, commits or issues.
