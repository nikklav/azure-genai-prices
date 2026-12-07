# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-07

### Added

- `azure-genai-prices refresh --strict` exits with status 2 when a meter
  cannot be classified, for use as a scheduled check.
- Python 3.14 support.

### Fixed

- A price fetch no longer aborts on a single timed-out or dropped request:
  transport errors are retried like rate limits, and the request timeout is
  60 s. `refresh` reports a failed fetch as an error line instead of a
  traceback.

## [0.3.0] - 2026-12-06

### Added

- GPT-6 meters ("Azure OpenAI GPT6"): the abbreviated context tiers
  `LoCo` / `ShCo`, glued versions (`6luna`, `61sol`, `61 terra`, and on gpt-5
  `54 mini`, `56luna`) and the `Rg` regional marker now parse onto the right
  model instead of inventing ids such as `gpt-6luna-sh-co-12hr`.
- `BillingMode.FLEX` for Azure's Flex meters (`Flex` / `Fl`), which were read
  as Standard meters of a separate `…-flex` model.
- `PriceKind.CACHE_WRITE_EXTENDED` and `Usage.cache_write_extended_tokens` for
  the 12-hour prompt-cache write meters (`Cd Wr 12hr`, `CdWr12h`).
- Image models. Token-billed ones (gpt-image-1.5, gpt-image-2, MAI-Image-2.x)
  price text and image tokens apart (`PriceKind.IMAGE_INPUT`,
  `IMAGE_CACHE_READ`, `IMAGE_OUTPUT`; `Usage.image_input_tokens`, …). FLUX
  bills per image (`PriceKind.IMAGE`, `Usage.images`) or per megapixel
  (`FIRST_MEGAPIXEL`, `MEGAPIXEL`, `INPUT_MEGAPIXEL`; `Usage.output_megapixels`,
  `Usage.input_megapixels`).
- Per-page document models: Mistral OCR and Document AI and Cohere Parser
  (`PriceKind.PAGE`, `ANNOTATED_PAGE`; `Usage.pages`, `Usage.annotated_pages`).
- Products "Microsoft Decision Models" (one flat rate for every token, entered
  as both input and output), "MAI Models" and "Azure BFL Flux Models".
- Token-billed Cohere Rerank v5.
- Deployment-name aliases: `mistral-ocr-4-0`, `cohere-rerank-v4.0-pro`,
  `cohere-rerank-v4.0-fast`, `decision-1.1` resolve to their price-list ids.
- `rate_card()`, and `azure-genai-prices price MODEL` without usage flags
  prints it. New CLI flags for cache writes, image tokens, images,
  megapixels, pages and search units.

### Changed

- A price asked for without a region ignores Azure Government regions, whose
  rates differ from the public cloud on most data-zone meters; pass their
  region to price them.
- Fine-tuning (SFT, RFT, prefill, sample, train, hosting), hourly `… Unit`
  meters, MAI transcription and web grounding are skipped instead of reported
  as parse failures.
- Bundled snapshot refreshed.

## [0.2.0] - 2026-08-11

### Added

- Third-party Foundry model catalogs: `DEFAULT_PRODUCTS` now includes
  "Azure Deepseek Models", "Azure Fireworks Models", "Azure Grok Models",
  "Azure Llama Models", "Azure Mistral Models" and "Azure Kimi". Their meters
  name models without the vendor ("V4 Flash", "K2.5 Thinking", bare "4.3"),
  so parsing is now product-aware: `parse_meter_name` takes an optional
  `product_name` and applies per-product rules — vendor prefixes
  (`deepseek-v4-flash`, `grok-4.3` instead of the GPT bare-version guess),
  the Grok "L" long-context suffix, the Fireworks "Cache"/"Ch" cached-input
  spellings, and aliases that join Kimi's cached meters onto their
  "Thinking" models. Fireworks-served deployments keep their `fw-` prefix
  (`fw-deepseek-v4-pro`): Azure prices them separately from the first-party
  deployments of the same model, and collapsing the two would average two
  different invoices.
- Mistral's per-page document services (OCR, Doc AI) are skipped as
  non-token meters rather than reported as parse failures.

### Fixed

- `refresh_from_azure(products=...)` and `fetch_and_store_prices(products=...)`
  with non-default products parsed **zero** meters: the store re-filtered the
  fetched rows against `DEFAULT_PRODUCTS` before parsing, so every
  custom-product refresh was silently discarded and priced everything at $0.
  The fetch layer is the only product filter now.

### Documentation

- Integration examples showing where each provider reports its token counts:
  the OpenAI Responses API, Chat Completions (whose field names differ), Azure
  OpenAI (where a deployment name is not a model id), LangChain, and
  langchain-azure-ai. Pinned by `tests/test_integrations.py`, which prices the
  same call through all three shapes and asserts they agree.

## [0.1.1] - 2026-08-01

### Fixed

- Retry on HTTP 429 and 5xx when fetching the price list. A full pull is a few
  dozen paged requests and Azure rate-limits it, so a 429 partway through is
  normal — but it aborted the whole fetch, which on a schedule means prices
  silently stop updating. Backs off exponentially, honours `Retry-After`, and
  still fails fast on a 4xx that will not fix itself.

### Documentation

- Corrected the Data Zone premium description. It is uniform *within* a zone —
  EU/US at +10% over Global, APAC at +20% — not "10% on some meters and 20% on
  others". The earlier wording came from comparing Global against APAC rows.

## [0.1.0] - 2026-07-31

Initial release.

### Added

- `calc_price(usage, model=..., deployment=..., mode=...)` returning a `Price` with
  `input_cost`, `output_cost`, `total_cost` and `meters_used`.
- `Usage` input type covering input, output and cache-read tokens.
- `DeploymentType` tiers (`GLOBAL`, `DATA_ZONE`, `REGIONAL`) so Data Zone deployments
  bill against their own Azure meters rather than OpenAI Global list prices — a
  10–20% difference that varies per meter.
- `BillingMode` support for `STANDARD`, `BATCH` and `PRIORITY` meters.
- Long-context billing via `ContextTier`: requests past the long-context threshold
  bill wholly on Azure's LongCo meters for both input and output.
- Price sourcing from the public Azure retail price list API
  (<https://prices.azure.com/api/retail/prices>), with no authentication required.
- Optional Redis-backed sync — `fetch_and_store_prices()`, `load_prices_from_redis()`
  and `refresh_from_azure()` — using the keys `azure_genai_prices:data` and
  `azure_genai_prices:updated_at`, available via the `redis` extra.
- Bundled price snapshot so the package works fully offline out of the box.
- Region-aware pricing. Azure's data zones are **not priced alike**:
  `5.4 mini Inp Dz` is $0.825/M across the EU and US and $0.90/M across APAC on
  the same effective date, and 187 meters vary this way. `calc_price(...,
  region=...)` selects one; without a region, a meter whose price varies raises
  `AmbiguousRegionPrice` rather than guessing. A region disambiguates rather
  than restricts — an unrecognised one still prices where every region agrees.
  `list_regions(model)` and `Meter.is_region_dependent` expose the dimension.
- Superseded prices are resolved per region. Azure keeps old rows in the feed
  alongside current ones, so an APAC repricing must not overwrite the EU price,
  and row order must not decide the answer. `parse_catalog(as_of=...)` prices
  the catalog as of any date, which makes an upcoming repricing testable.
- Introspection helpers `list_models()` and `get_meters(model)`, plus the
  `ModelNotFound`, `PriceNotFound` and `AmbiguousRegionPrice` exceptions.
- CLI with `refresh`, `price`, `models` and `coverage` subcommands.

### Notes

- Every path that cannot find a rate raises rather than returning zero. A $0
  cost recorded against a real invoice is the failure this package exists to
  prevent, so cached-only and cache-write-only usage on a deployment with no
  meters is an error, not free. `Usage` likewise rejects negative token counts
  instead of producing a negative cost that cancels real spend out of an
  aggregate.
- Meters that cannot be classified are reported, never dropped. The bundled
  snapshot parses 1024 meters with zero failures, asserted by the test suite so
  that a new Azure naming style fails the build instead of going quiet.

[Unreleased]: https://github.com/nikklavzar/azure-genai-prices/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/nikklavzar/azure-genai-prices/releases/tag/v0.4.0
[0.3.0]: https://github.com/nikklavzar/azure-genai-prices/releases/tag/v0.3.0
[0.2.0]: https://github.com/nikklavzar/azure-genai-prices/releases/tag/v0.2.0
[0.1.1]: https://github.com/nikklavzar/azure-genai-prices/releases/tag/v0.1.1
[0.1.0]: https://github.com/nikklavzar/azure-genai-prices/releases/tag/v0.1.0
