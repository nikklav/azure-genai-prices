# azure-genai-prices

Accurate cost calculation for **Azure AI Foundry / Azure OpenAI** deployments.

Every general-purpose price library ships OpenAI **Global** list prices. Azure meters
each model separately per deployment tier, and a **Data Zone** deployment costs
10–20% more than Global. If you cost an Azure Data Zone deployment against OpenAI
list prices, you under-report your spend — and the error is not a flat percentage
you can multiply out afterwards.

This package reads Azure's own public retail price list and bills against the meter
your deployment actually uses.

## Install

```bash
pip install azure-genai-prices
```

Optional Redis-backed price sync:

```bash
pip install azure-genai-prices[redis]
```

The package ships a bundled price snapshot, so it works offline with no
configuration.

## Quick start

```python
from azure_genai_prices import Usage, calc_price, DeploymentType, BillingMode

usage = Usage(input_tokens=100_000, output_tokens=2_000, cache_read_tokens=80_000)

price = calc_price(
    usage,
    model="gpt-5.6-luna",
    deployment=DeploymentType.DATA_ZONE,  # or .GLOBAL / .REGIONAL; default GLOBAL
)

price.input_cost  # Decimal
price.output_cost  # Decimal
price.total_cost  # Decimal
price.meters_used  # list[str] — the Azure meter names actually applied
```

Batch and Priority Processing deployments use different meters:

```python
price = calc_price(usage, model="gpt-5.4", mode=BillingMode.BATCH)
```

`BillingMode.STANDARD` is the default; `BATCH` bills at roughly 50% and `PRIORITY`
at roughly 2x, per Azure's published meters — the library uses the real published
rate, not a multiplier.

Not every model is offered on every mode: `gpt-5.6-luna` has Standard and
Priority meters but no Batch one. Asking for a mode Azure does not publish
raises `PriceNotFound` rather than quietly falling back to a rate you are not
billed at.

Other public names: `ContextTier`, `Price`, `Meter`, `ModelNotFound`,
`PriceNotFound`, `list_models()`, `get_meters(model)`.

## Integrations — where the token counts live

Every example below does the same two things: pull the token counts out of a
provider response, and hand them to `Usage`. The only hard part is that each
API names those fields differently, and one of them is easy to get subtly
wrong.

**Cached tokens are a subset of the input tokens** in both the OpenAI and
LangChain shapes — OpenAI's docs say so explicitly ("Cached tokens are
considered a subset of the total input tokens"). `Usage` treats them the same
way: it subtracts them out and bills only the remainder at the full rate.

So pass the provider's numbers through unchanged. Subtracting the cached
tokens from `input_tokens` yourself makes the uncached ones **disappear from
the bill entirely** — `Usage` clamps `cache_read_tokens` to `input_tokens`, so
a 100k-token call to gpt-5.6-luna with an 80k cache hit costs $0.0031 instead
of $0.0088, a 65% understatement that looks perfectly plausible in a report.

**Reasoning tokens need no special handling.** They are already counted inside
`output_tokens`, and Azure bills them at the output rate.

### OpenAI SDK — Responses API

The current default surface. Usage is `input_tokens` / `output_tokens`, with
cached reads nested under `input_tokens_details`.

```python
from openai import OpenAI
from azure_genai_prices import DeploymentType, Usage, calc_price

client = OpenAI()
response = client.responses.create(model="gpt-5.6-luna", input="Hello!")

u = response.usage
price = calc_price(
    Usage(
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=u.input_tokens_details.cached_tokens,
    ),
    model="gpt-5.6-luna",
    deployment=DeploymentType.DATA_ZONE,
    region="swedencentral",
)
print(price.total_cost)
```

### OpenAI SDK — Chat Completions

Same client, **different field names** — `prompt_tokens` / `completion_tokens`,
with the details under `prompt_tokens_details`. Reading a Chat Completions
response as if it were a Responses one is the most common way to end up
recording zero cost.

```python
completion = client.chat.completions.create(
    model="gpt-5.6-luna",
    messages=[{"role": "user", "content": "Hello!"}],
)

u = completion.usage
details = u.prompt_tokens_details
usage = Usage(
    input_tokens=u.prompt_tokens,
    output_tokens=u.completion_tokens,
    cache_read_tokens=getattr(details, "cached_tokens", 0) or 0,
    # Chat Completions reports cache WRITES; the Responses API does not.
    cache_write_tokens=getattr(details, "cache_write_tokens", 0) or 0,
)
```

### Azure OpenAI

Identical response shapes — only the client differs. The catch is that you call
a **deployment**, and a deployment can be named anything: `calc_price` needs the
underlying model id, not `my-prod-luna`. Keep the mapping explicit.

```python
from openai import AzureOpenAI

client = AzureOpenAI(
    azure_endpoint="https://my-resource.openai.azure.com",
    api_key="...",
    api_version="2026-01-01-preview",
)

DEPLOYMENT_TO_MODEL = {"my-prod-luna": "gpt-5.6-luna"}
deployment = "my-prod-luna"

response = client.responses.create(model=deployment, input="Hello!")
u = response.usage
price = calc_price(
    Usage(
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=u.input_tokens_details.cached_tokens,
    ),
    model=DEPLOYMENT_TO_MODEL[deployment],
    deployment=DeploymentType.DATA_ZONE,
    region="swedencentral",  # the region of the Azure resource above
)
```

### LangChain

`AIMessage.usage_metadata` is provider-independent: `input_tokens`,
`output_tokens`, and an `input_token_details` dict whose `cache_read` key
appears once a prefix is being reused.

```python
from langchain.chat_models import init_chat_model
from azure_genai_prices import DeploymentType, Usage, calc_price

model = init_chat_model("gpt-5.6-luna")
message = model.invoke("Hello!")

meta = message.usage_metadata
details = meta.get("input_token_details") or {}
price = calc_price(
    Usage(
        input_tokens=meta["input_tokens"],
        output_tokens=meta["output_tokens"],
        cache_read_tokens=details.get("cache_read", 0),
        cache_write_tokens=details.get("cache_creation", 0),
    ),
    model="gpt-5.6-luna",
    deployment=DeploymentType.DATA_ZONE,
    region="swedencentral",
)
```

`usage_metadata` is `None` on a streamed message unless you ask for it
(`stream_usage=True` on the model, or aggregate the chunks) — guard for that
before indexing, or a streaming call silently costs nothing.

### langchain-azure-ai

`AzureAIChatCompletionsModel` fills `usage_metadata` like any other LangChain
model, but its raw payload sits under `response_metadata["token_usage"]` rather
than the `["usage"]` every other integration uses. If you read the raw metadata
(to get at a field LangChain does not surface), that difference will bite.

```python
raw = message.response_metadata.get("token_usage") or message.response_metadata.get("usage") or {}
```

### Anything else

`Usage` is a plain dataclass, so adapting a shape it has not seen is a matter of
naming four numbers:

```python
Usage(
    input_tokens=...,  # total prompt tokens, INCLUDING cached ones
    output_tokens=...,  # completion tokens; reasoning tokens are inside this
    cache_read_tokens=...,  # prefix served from cache, a subset of input_tokens
    cache_write_tokens=...,  # only where the provider reports it
)
```

## Why not genai-prices?

`genai-prices` and similar libraries are excellent for OpenAI-direct, Anthropic and
the rest. They publish OpenAI's Global list price for a model. Azure prices the same
model differently depending on where it is deployed, and the Data Zone premium
varies per meter:

| Model | Meter | Global | Data Zone (US) | Data Zone (EU) | Data Zone (APAC) |
|---|---|---|---|---|---|
| gpt-6-luna | input | $0.10 / M | $0.11 / M | $0.12 / M | not offered |
| gpt-5.6-luna | input | $0.20 / M | $0.22 / M | $0.22 / M | not offered |
| gpt-5.4-mini | input | $0.75 / M | $0.825 / M | $0.825 / M | $0.90 / M |

The point that table should make: **"the Data Zone price" is not one
number.** Azure runs several data zones and does not price them alike. Through
the gpt-5 generation the EU and US zones sat at +10% over Global and APAC at
+20%; from gpt-6 on, the EU zone is at +20% too, so even EU and US differ. The
retail feed distinguishes the zones only by region. Read a rate without
pinning the region and you get whichever row the API returned first.

## Regions

Where a meter is priced differently between data zones, `calc_price` refuses to
guess:

```python
from azure_genai_prices import AmbiguousRegionPrice

calc_price(usage, model="gpt-5.4-mini", deployment=DeploymentType.DATA_ZONE)
# AmbiguousRegionPrice: '5.4 mini Inp Dz 1M Tokens' is priced differently per
# region (8.25E-7 in centralus, eastus, eastus2 +11 more; 9E-7 in australiaeast,
# …). Pass region= to pick one.

calc_price(
    usage, model="gpt-5.4-mini", deployment=DeploymentType.DATA_ZONE, region="northeurope"
)  # $0.825 / M
```

Azure Government regions (`usgovvirginia`, `usgovarizona`) carry their own,
higher rates. They never make a public-cloud price ambiguous: a call without a
region resolves against the public regions only, and a Government deployment
passes its region explicitly.

Pass `region` as the ARM region id of the deployment (`northeurope`,
`swedencentral`, `japaneast`, …). It **disambiguates rather than restricts**: for
the ~85% of meters priced identically everywhere, an unrecognised region still
returns the price, because Azure's published region list lags real availability.
`list_regions(model)` shows what a model is sold in, and `Meter.is_region_dependent`
flags the ones where it matters.

## Deployment tiers

`DeploymentType` maps to how the deployment was created in Azure AI Foundry:

| Value | Azure deployment |
|---|---|
| `GLOBAL` | Global Standard / Global Provisioned — cheapest, no residency guarantee |
| `DATA_ZONE` | Data Zone Standard — EU/US zones at +10% over Global, APAC at +20%, and **not priced alike between zones** (see [Regions](#regions)) |
| `REGIONAL` | Regional (single-region) Standard |

`BillingMode` selects the processing tier on top of that: `STANDARD` (default),
`BATCH`, `PRIORITY`, and `FLEX` (Azure's "Flex" meters, about half of Standard;
Global only).

Pick the one that matches the deployment your requests actually go to. Using the
wrong tier is the single most common source of cost drift.

## Long-context billing

Azure bills long-context requests on separate "LongCo" meters. A request whose
prompt exceeds roughly 272k tokens bills **wholly** on the higher long-context
meters — both input and output — rather than splitting per token at the boundary.
`calc_price` detects the tier from the usage you pass and selects the correct
meters; `price.meters_used` shows which ones were applied, and `ContextTier` is
exposed if you need to reason about the boundary yourself.

## Extended prompt-cache retention

From gpt-5.6 on, Azure meters cache writes made with the extended (12-hour)
retention on their own "12hr" meters, at about twice the default write rate.
Pass those writes as `cache_write_extended_tokens`; a model without a separate
12-hour meter bills them as ordinary writes.

## Images, pages and megapixels

Not every model is billed per text token. `Usage` carries the other units, and
`calc_price` picks the matching meters:

| Model family | Billed on | `Usage` fields |
|---|---|---|
| gpt-image-1.5, gpt-image-2, MAI-Image-2.x | text and image tokens, priced apart | `input_tokens` (text), `cache_read_tokens`, `output_tokens` (text), `image_input_tokens`, `image_cache_read_tokens`, `image_output_tokens` |
| FLUX.2 [pro] | first megapixel of each image, each further megapixel, reference-image megapixels | `images`, `output_megapixels`, `input_megapixels` |
| FLUX.2 [flex] | output and reference megapixels | `output_megapixels`, `input_megapixels` |
| FLUX 1.1 [pro], FLUX.1 Kontext [pro] | one image | `images` |
| Mistral OCR, Mistral Document AI, Cohere Parser | one page (annotated pages on their own meter) | `pages`, `annotated_pages` |
| Cohere Rerank v4 | 1000 search units | `search_units` |

Azure publishes no per-image meter for gpt-image or MAI-Image: their cost
depends on the image's size and quality only through the number of image
tokens it takes, which the response reports. Pass the image API's
`input_tokens_details.text_tokens` as `input_tokens` and its `image_tokens` as
`image_input_tokens`, never their sum in both.

```python
calc_price(
    Usage(images=1, output_megapixels=1.05),
    model="flux.2-pro",
    deployment=DeploymentType.DATA_ZONE,
    region="swedencentral",
)
calc_price(Usage(pages=12), model="mistral-ocr-4-0", deployment="data_zone")
```

`rate_card(model, deployment, mode, region)` lists every rate a model is billed
at, per token for the token kinds and per unit for the rest.

## Redis sync

The intended production shape is one scheduled job that fetches prices and stores
them, with every worker process loading the shared snapshot at startup instead of
calling the Azure API itself.

```python
from azure_genai_prices import (
    fetch_and_store_prices,
    load_prices_from_redis,
    refresh_from_azure,
)

fetch_and_store_prices(redis_url="redis://localhost:6379/2")  # scheduled job
load_prices_from_redis(redis_url="redis://localhost:6379/2")  # process startup
refresh_from_azure()  # no Redis: straight into memory
```

Keys written: `azure_genai_prices:data` and `azure_genai_prices:updated_at`.

Redis is an optional extra. If you call none of these, the bundled snapshot is used.

## CLI

```bash
azure-genai-prices refresh [--output PATH] [--strict]
azure-genai-prices price gpt-5.6-luna --input-tokens 100000 --output-tokens 2000 --deployment data-zone
azure-genai-prices models [--filter TEXT] [-v]
azure-genai-prices price gpt-5.4-mini --input-tokens 1000000 --deployment data-zone --region northeurope
azure-genai-prices price gpt-6-luna --deployment data-zone --region swedencentral   # rate card
azure-genai-prices price flux.2-pro --images 1 --megapixels 2 --deployment data-zone
azure-genai-prices coverage
```

`price` with no usage flags prints the model's rate card for the deployment,
mode and region. The usage flags cover tokens (`--input-tokens`,
`--cached-tokens`, `--cache-write-tokens`, `--output-tokens`,
`--image-input-tokens`, `--image-output-tokens`) and units (`--images`,
`--megapixels`, `--input-megapixels`, `--pages`, `--search-units`).

`refresh` pulls the live price list (a few minutes; Azure rate-limits the
pull and the fetcher retries). With `--strict` it exits with status 2 when any
meter could not be classified, which makes it usable as a scheduled check.

`coverage` reports how many Azure meters parsed cleanly, how many were skipped as
out of scope, and how many failed to parse — useful when Azure introduces a new
meter naming pattern.

## How prices are sourced

Prices come from Azure's public retail price list API,
<https://prices.azure.com/api/retail/prices> — no authentication, no API key, no
subscription required.

Covered products: the Azure OpenAI catalogs (chat, GPT-5 and GPT-6 families,
embeddings, gpt-image), Cohere (rerank, embed, parser), Microsoft Decision,
MAI (MAI-Image, MAI code and cyber models), Black Forest Labs FLUX, and the
third-party Foundry catalogs — DeepSeek (`deepseek-v4-flash`,
`deepseek-r1`, …), xAI Grok (`grok-4.3`, `grok-code-fast-1`, …), Llama,
Mistral (`mistral-large-3`, `codestral`, …), Moonshot Kimi
(`kimi-k2.5-thinking`, …) and the Fireworks-served deployments. Fireworks
models keep a `fw-` prefix (`fw-deepseek-v4-pro`): Azure prices them
separately from the first-party deployment of the same model, so the two must
not be collapsed into one id.

Azure only ever changes these prices on the **first of a month**: across 20,390
meter rows, zero carry a non-month-start effective date. A daily (or even
six-hourly) refresh is therefore more than sufficient; there is no benefit to
polling more aggressively.

## Limitations

- **Prices are retail.** Enterprise agreements, committed-use discounts, reservations
  and private pricing are not visible in the public API and will differ from what
  this library reports.
- **Azure sets its own rates and lags OpenAI.** When OpenAI changes a list price,
  Azure may follow later, or not at all, or at a different number. Do not treat this
  library's output as a proxy for OpenAI-direct pricing.
- **Meter coverage is limited to generative AI meters** that the parser recognises.
  Run `azure-genai-prices coverage` to see what was skipped. Fine-tuning
  (training, hosting, sampling), Sora and other video, realtime audio, hourly
  transcription, web grounding, provisioned throughput and the retired
  flat-rate completion models are out of scope by design.
- Currency is USD as published by the retail API.

## Releasing

Releases publish to PyPI through GitHub Actions using Trusted Publishing, so no
API token is stored in the repo or in CI. `.github/workflows/release.yml` runs
the test suite, builds, and uploads — triggered by publishing a GitHub Release
(or manually via `workflow_dispatch`). Bump `version` in `pyproject.toml` (the
only place it is written) and add a `CHANGELOG.md` entry first.

A scheduled workflow, `.github/workflows/price-watch.yml`, pulls the live price
list on the second of each month and fails if Azure has introduced a meter the
parser cannot classify.

## Contributing

Issues and pull requests are welcome. To work on the package:

```bash
uv sync --all-extras
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

CI runs the same commands on Python 3.11 through 3.14. New pricing behaviour
should come with a test, and meter-parsing changes should keep
`azure-genai-prices coverage` at or above its current numbers.

Working with an AI coding assistant? [`AGENTS.md`](AGENTS.md) has the project
rules, and [`.agents/skills/`](.agents/README.md) the step-by-step procedures
for the recurring tasks: supporting new Azure meter names, refreshing the
snapshot, reviewing, committing and releasing.

## License

MIT — see [LICENSE](LICENSE).
