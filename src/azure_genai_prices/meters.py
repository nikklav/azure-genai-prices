"""Parsing Azure meter names into structured prices.

Azure's meter names are terse, abbreviated, and inconsistent between model
generations — the same concept appears half a dozen ways::

    GPT 5 Mini cchd Inpt DZone 1M Tokens     -> gpt-5-mini,     cache read, data zone
    GPT 5.1 cd inp Dz 1M Tokens              -> gpt-5.1,        cache read, data zone
    5.4 mini Inp Dz 1M Tokens                -> gpt-5.4-mini,   input,      data zone
    5.6 luna ShortCo Cd Wr Std DZ 1M Tokens  -> gpt-5.6-luna,   cache write, data zone
    text embedding 3 large DZ Tokens         -> text-embedding-3-large,    data zone
    Rerank v4 Fast DZ Search                 -> cohere-rerank-v4-fast, search unit
    6luna ShCo Cd Wr 12hr Dz 1M Tokens       -> gpt-6-luna,     extended cache write
    gpt img 1.5 out img DZ 1M Tokens         -> gpt-image-1.5,  image output
    Flux 2 Pro Initial MP DZ Megapixel       -> flux.2-pro,     first megapixel
    OCR 4 DZ Pages                           -> mistral-ocr-4,  page

Rather than a regex per generation — which rots the moment Azure ships a new
naming style — the parser tokenises the name and classifies each token against
a vocabulary. Whatever tokens are left over are the model name.

Meters we cannot classify are **reported, never silently dropped**: a missing
meter means a $0 cost recorded against a real invoice, which is the failure
mode this whole library exists to prevent. See `parse_catalog`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field
from dataclasses import replace
from datetime import UTC
from datetime import datetime
from decimal import Decimal

from .types import BillingMode
from .types import ContextTier
from .types import DeploymentType
from .types import Meter
from .types import MeterKey
from .types import PriceKind

# --- token vocabularies ----------------------------------------------------
# Order matters only within a category; the parser checks longest-first.

_DEPLOYMENT_TOKENS: dict[str, DeploymentType] = {
    "dzone": DeploymentType.DATA_ZONE,
    "datazone": DeploymentType.DATA_ZONE,
    "dz": DeploymentType.DATA_ZONE,
    "glbl": DeploymentType.GLOBAL,
    "global": DeploymentType.GLOBAL,
    "gl": DeploymentType.GLOBAL,
    "regnl": DeploymentType.REGIONAL,
    "rgnl": DeploymentType.REGIONAL,
    "regional": DeploymentType.REGIONAL,
    "rg": DeploymentType.REGIONAL,
}

_MODE_TOKENS: dict[str, BillingMode] = {
    "batch": BillingMode.BATCH,
    "pp": BillingMode.PRIORITY,
    "std": BillingMode.STANDARD,
    "flex": BillingMode.FLEX,
    "fl": BillingMode.FLEX,
}

_CONTEXT_TOKENS: dict[str, ContextTier] = {
    "longco": ContextTier.LONG,
    "shortco": ContextTier.SHORT,
    "loco": ContextTier.LONG,
    "shco": ContextTier.SHORT,
}

_INPUT_TOKENS = {"inp", "inpt", "input", "in"}
_OUTPUT_TOKENS = {"opt", "outp", "outpt", "out", "output"}
# "cache" / "ch" are how the Fireworks-served meters spell it ("FW GLM 5 Cache
# Inp DZ", "FW DeepSeek-V4-Pro Ch Inp DZ"). No other product uses a standalone
# "ch" token, verified against the full retail list.
_CACHED_TOKENS = {"cchd", "ccchd", "cd", "cached", "cach", "cache", "ch"}
_WRITE_TOKENS = {"wr", "write"}
#: Extended (12-hour) prompt-cache retention on a cache-write meter.
_EXTENDED_TOKENS = {"12hr", "12h"}
_SEARCH_TOKENS = {"search"}

#: Per-unit meters, named by the unit Azure bills ("OCR 4 DZ Pages",
#: "Flux 1.1 Pro Dzone Images", "Flux 2 Pro MP DZone Megapixel").
_PAGE_TOKENS = {"pages", "page"}
_IMAGES_TOKENS = {"images"}
_MEGAPIXEL_TOKENS = {"megapixel", "megapixels"}
#: Qualifiers that only mean something on those unit meters.
_ANNOTATED_TOKENS = {"annot", "annotation", "annotations"}
_FIRST_MEGAPIXEL_TOKENS = {"initial"}
_REFERENCE_TOKENS = {"ref"}
_MEGAPIXEL_NOISE = {"mp"}

#: Modality of a token-billed image model's meter ("gpt img 1.5 in cd img",
#: "Image 2.6 Text Input"). Read only on image models: the audio meters use
#: "txt" as part of distinct model ids ("gpt aud 1.5 txt inp").
_IMAGE_MODALITY_TOKENS = {"img", "image"}
_TEXT_MODALITY_TOKENS = {"txt", "text"}
_IMAGE_MODEL_HEADS = {"img", "image"}

# Noise that carries no pricing meaning.
_DROP_TOKENS = {"tokens", "token", "1m", "1k", "unit", "units", "gpt"}

#: Leftover-token fixups, applied after the model name is assembled. Keeps the
#: general parser honest instead of teaching it about individual products.
_MODEL_ALIASES: dict[str, str] = {
    "embedding-ada": "text-embedding-ada-002",
    "ada": "text-embedding-ada-002",
    "text-embedding-3-large-grader": "text-embedding-3-large",
    "rerank-v4-fast": "cohere-rerank-v4-fast",
    "rerank-v4-pro": "cohere-rerank-v4-pro",
    "embed-v4-txt": "cohere-embed-v4",
    "command-a": "cohere-command-a",
    "command-a-plus": "cohere-command-a-plus",
    "embed-v4-img": "cohere-embed-v4-image",
    "rerank-v5-fast": "cohere-rerank-v5-fast",
    "rerank-v5-pro": "cohere-rerank-v5-pro",
    "parser-v5": "cohere-parser-v5",
    # "gpt img 1.5" loses its "gpt" token to _DROP_TOKENS; "Image 2" under
    # "Azure OpenAI Media" is gpt-image-2 (MAI's own "Image 2" is scoped by
    # its product rules and never reaches this table).
    "img-1.5": "gpt-image-1.5",
    "img-1": "gpt-image-1",
    "img-1-mini": "gpt-image-1-mini",
    "image-1": "gpt-image-1",
    "image-1.5": "gpt-image-1.5",
    "image-2": "gpt-image-2",
    # Azure spells the same GPT-4o snapshot both glued and hyphenated.
    "gpt-4o-mini0718": "gpt-4o-mini-0718",
    "gpt-4o-0806": "gpt-4o",
}

#: Products whose meters this library understands. Azure files GenAI models
#: under several product names; anything else (Speech, Dall-E, Assistants,
#: provisioned-throughput units) is out of scope and skipped quietly.
DEFAULT_PRODUCTS = (
    "Azure OpenAI",
    "Azure OpenAI GPT5",
    "Azure OpenAI Embedding",
    "Cohere Models",
    # Third-party Foundry model catalogs. Their meters name models without the
    # vendor ("V4 Flash", "K2.5 Thinking", "4.3"), which `_PRODUCT_RULES`
    # compensates for.
    "Azure Deepseek Models",
    "Azure Fireworks Models",
    "Azure Grok Models",
    "Azure Llama Models",
    "Azure Mistral Models",
    "Azure Kimi",
    # First-party Microsoft models and image generation.
    "Microsoft Decision Models",
    "MAI Models",
    "Azure BFL Flux Models",
)

#: Meters that price something other than per-token inference. Skipped without
#: being counted as parse failures.
_NON_TOKEN_MARKERS = (
    "provisioned",
    "ptu",
    "dall-e",
    "speech",
    "whisper",
    "assistants",
    "code-interpreter",
    "session",
    "characters",
    "file-search",
    "file search",
    "hosting",
    "hstng",
    "grader",
    # A model-less catch-all meter that prices no inference.
    "standard unit",
    # Legacy base-completion models bill one flat rate with no input/output
    # split; there is no honest way to map them onto this model.
    "babbage-002",
    "davinci-002",
    "curie-002",
    # Realtime preview prices audio and text as separate components, a
    # dimension this library does not model yet.
    "realtimeprvw",
    "realtime",
    # Video generation is priced per second / per clip, not per token.
    "sora",
    "video",
    # MAI transcription bills per hour of audio.
    "mai-transcribe",
    # Web grounding bills per call.
    "grounding",
    # A glued fine-tuning-hosting meter ("Ministral 3bFTregnl") that the
    # space-delimited " ft " marker cannot see.
    "ftregnl",
    # Fine-tuning: training is billed per training token and hosting per hour,
    # neither of which is an inference rate.
    "ft-trng",
    "fine-tune",
    "ft training",
    " ft ",
    # Fine-tuning jobs (supervised / reinforcement), their training-token and
    # sampling meters, and hourly hosting.
    " sft ",
    " rft ",
    " prefill ",
    " sample ",
    " train ",
    " host ",
    # Retired single-rate completion meters (Az-Davinci-002, Az-GPT-3.5-turbo,
    # Az-Embeddings-Ada). They bill one flat rate with no input/output split,
    # so there is no honest way to map them onto this model.
    "az-babbage",
    "az-davinci",
    "az-curie",
    "az-ada",
    "az-gpt",
    "az-embeddings",
)

#: Models whose meters carry no input/output token because they only ever
#: consume input. Azure names them e.g. "text embedding 3 large DZ Tokens",
#: "Rerank V5 Fast DZ 1M Tokens".
_INPUT_ONLY_MARKERS = ("embed", "rerank")

#: A meter that names no model at all ("- 1M Tokens"): a placeholder row that
#: prices nothing identifiable.
_MODELLESS_RE = re.compile(r"^[\s\-]*(1[mk]\s*)?tokens?$", re.IGNORECASE)


@dataclass(frozen=True)
class _ProductRules:
    """How a third-party product's meters name their models.

    Azure OpenAI meters spell the vendor into the name (or the bare-version
    heuristic in `_normalise_model` recovers it); the third-party catalogs
    mostly do not — "V4 Flash" under "Azure Deepseek Models" IS
    deepseek-v4-flash. Rules are looked up by product-name prefix, so the
    treatment stays scoped: a bare "V3.2" only becomes a DeepSeek model when
    the Deepseek product says so.
    """

    #: Prepended (with a hyphen) unless the model already starts with it or
    #: with one of ``prefix_exempt``.
    prefix: str = ""
    prefix_exempt: tuple[str, ...] = ()
    #: Fixups applied both before and after prefixing, so an alias can match
    #: the raw leftover tokens ("grok4-fast") or the prefixed name
    #: ("kimi-k2.5").
    aliases: dict[str, str] = field(default_factory=dict)
    #: Tokens that mark the long-context tier only under this product ("L" on
    #: the Grok meters) — too short to trust globally.
    long_context_tokens: frozenset[str] = frozenset()
    #: Tokens that are part of a model name under this product even though
    #: they carry meaning elsewhere ("Flex" is FLUX.2 [flex], not the Flex
    #: billing mode).
    literal_tokens: frozenset[str] = frozenset()
    #: Tier of a meter that names none. The older Azure OpenAI meters without
    #: a marker are regional; BFL's unmarked meters are its Global ones.
    default_deployment: DeploymentType = DeploymentType.REGIONAL
    #: The product bills every token at one rate and names no component
    #: ("Decision 1.1 DZ 1M Tokens"); such a meter prices input and output.
    flat_rate: bool = False


_MISTRAL_ALIASES = {
    "mistral-doc-ai-2505": "mistral-document-ai-2505",
    "mistral-doc-ai-2512": "mistral-document-ai-2512",
}

_PRODUCT_RULES: dict[str, _ProductRules] = {
    # "V4 Flash Inp DZ" -> deepseek-v4-flash; MAI-DS-R1 is Microsoft's
    # post-trained variant and keeps its own name.
    "Azure Deepseek Models": _ProductRules(
        prefix="deepseek",
        prefix_exempt=("mai",),
    ),
    # Fireworks-served deployments are distinct SKUs with their own prices —
    # "FW DeepSeek-V4-Pro" is priced differently from the first-party
    # "V4 Pro" — so the fw- prefix is kept, mirroring Azure's own naming.
    # "FW GPT OSS 120B" loses its "gpt" token to _DROP_TOKENS, matching the
    # established oss-120b id from the "Azure OpenAI OSS Models" product.
    "Azure Fireworks Models": _ProductRules(),
    # "4.3 Inp DZ" -> grok-4.3 (NOT the gpt- bare-version heuristic), and the
    # trailing "L" on its meters marks the long-context tier.
    "Azure Grok Models": _ProductRules(
        prefix="grok",
        aliases={"grok4-fast": "grok-4-fast"},
        long_context_tokens=frozenset({"l"}),
    ),
    "Azure Llama Models": _ProductRules(prefix="llama"),
    # "MM3.5" is Azure's abbreviation of Mistral Medium 3.5; "OCR 4" is
    # mistral-ocr-4 and "Doc AI 2512" mistral-document-ai-2512.
    "Azure Mistral Models": _ProductRules(
        prefix="mistral",
        prefix_exempt=("ministral", "mnstrl", "codestral"),
        aliases={"mm3.5": "mistral-medium-3.5", **_MISTRAL_ALIASES},
    ),
    # The cached meters drop the "Thinking" the input/output meters carry
    # ("K2.5 cached DZ" vs "K2.5 Thinking Inp DZ"); the aliases join them
    # back onto one model.
    "Azure Kimi": _ProductRules(
        prefix="kimi",
        aliases={
            "kimi-k2.5": "kimi-k2.5-thinking",
            "kimi-k2.6": "kimi-k2.6-thinking",
        },
    ),
    # "Decision 1.1 DZ 1M Tokens" -> microsoft-decision-1.1, one rate for
    # every token.
    "Microsoft Decision Models": _ProductRules(prefix="microsoft", flat_rate=True),
    # "Image 2.6 Image Input DZ" -> mai-image-2.6; "Cyber-2-Flash" ->
    # mai-cyber-2-flash. "Img" is a shortened "Image" on a few meters.
    "MAI Models": _ProductRules(
        prefix="mai",
        aliases={
            "mai-img-2.6-flash": "mai-image-2.6-flash",
            "mai-img-2.6": "mai-image-2.6",
        },
    ),
    # Ids follow Azure's model catalog: FLUX.2-pro, FLUX.2-flex,
    # FLUX-1.1-pro, FLUX.1-Kontext-pro. The global FLUX.2 reference meter
    # omits "Pro" ("Flux 2 Ref MP Megapixel").
    "Azure BFL Flux Models": _ProductRules(
        prefix="flux",
        aliases={
            "flux-2-pro": "flux.2-pro",
            "flux-2": "flux.2-pro",
            "flux-flex": "flux.2-flex",
            "flux-kontext-pro": "flux.1-kontext-pro",
        },
        literal_tokens=frozenset({"flex"}),
        default_deployment=DeploymentType.GLOBAL,
    ),
}


def _rules_for_product(product_name: str) -> _ProductRules | None:
    for product_prefix, rules in _PRODUCT_RULES.items():
        if product_name.startswith(product_prefix):
            return rules
    return None


_SPLIT_RE = re.compile(r"[\s\-_/]+")

#: Azure glues words together in camelCase on some meters ("BatchOutp",
#: "DataZone"), which would otherwise hide a real price behind an
#: unrecognised token.
_CAMEL_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")

#: Two-word spellings of single-token concepts, normalised AFTER camelCase
#: expansion — which is itself what splits "ShortCo" into "short co" — and
#: before tokenising.
_PHRASE_FIXUPS = (
    (" data zone", " datazone"),
    ("short co", "shortco"),
    ("long co", "longco"),
    # Vendor names the camelCase split cuts in half ("DeepSeekV3.2" ->
    # "deep seek v3.2", "MiniMax M2.5" -> "mini max m2.5").
    ("deep seek", "deepseek"),
    ("mini max", "minimax"),
    # "CdWr12h" camel-splits to "cd wr12h".
    ("wr12h", "wr 12h"),
)

#: Abbreviated context tiers ("LoCo", "ShCo" camel-split), matched as whole
#: words so no model name is touched.
_CONTEXT_PHRASE_RE = re.compile(r"\b(lo|sh) co\b")


@dataclass
class ParseReport:
    """What `parse_catalog` made of a raw Azure price list."""

    parsed: int = 0
    skipped: int = 0
    failed: list[str] | None = None

    def __post_init__(self) -> None:
        if self.failed is None:
            self.failed = []

    @property
    def ok(self) -> bool:
        return not self.failed


def _tokenise(meter_name: str) -> list[str]:
    expanded = _CAMEL_RE.sub(" ", meter_name.strip()).lower()
    for phrase, replacement in _PHRASE_FIXUPS:
        expanded = expanded.replace(phrase, replacement)
    expanded = _CONTEXT_PHRASE_RE.sub(r"\1co", expanded)
    return [t for t in _SPLIT_RE.split(expanded) if t]


def _is_skippable(meter_name: str, product_name: str) -> bool:
    if _MODELLESS_RE.match(meter_name.strip()):
        return True
    # "... Dz Unit" meters bill per hour (hosting, training, live sessions).
    if meter_name.strip().lower().endswith(" unit"):
        return True
    blob = f"{product_name} {meter_name} ".lower()
    return any(marker in blob for marker in _NON_TOKEN_MARKERS)


def _normalise_model(parts: list[str], rules: _ProductRules | None = None) -> str:
    """Turn leftover tokens into a canonical model id.

    Azure writes the same model as "GPT 5 Mini", "gpt-5-mini" and (for newer
    generations) bare "5.4 mini". Everything collapses to the OpenAI-style id.
    Under a product with `_ProductRules`, the product's own vendor prefix wins
    and the bare-version-is-GPT heuristic is suppressed — "4.3" under
    "Azure Grok Models" is grok-4.3, not a GPT.
    """
    name = "-".join(parts).strip("-")
    name = re.sub(r"-+", "-", name)
    if not name:
        return ""
    if rules is not None:
        name = rules.aliases.get(name, name)
        if rules.prefix and not name.startswith((rules.prefix, *rules.prefix_exempt)):
            name = f"{rules.prefix}-{name}"
        name = rules.aliases.get(name, name)
        return name
    # Bare version numbers ("5.4-mini", "5-6-luna") are GPT models.
    if re.match(r"^\d", name):
        name = f"gpt-{name}"
    # "gpt-5-4-mini" and "gpt-5-6-luna" are Azure spellings of "gpt-5.4-mini".
    name = re.sub(r"^gpt-(\d)-(\d)(?=-|$)", r"gpt-\1.\2", name)
    # From gpt-5 on, Azure also glues the version: "54 mini" is gpt-5.4-mini,
    # "56luna" gpt-5.6-luna, "61sol" gpt-6.1-sol, "6luna" gpt-6-luna. Older
    # generations keep their own glued ids ("gpt-35-turbo", "gpt-4o").
    name = re.sub(r"^gpt-([5-9])(\d)(?=[a-z]|-|$)", r"gpt-\1.\2", name)
    name = re.sub(r"^(gpt-[5-9](?:\.\d)?)(?=[a-z]{3,})", r"\1-", name)
    return _MODEL_ALIASES.get(name, name)


def parse_meter_name(meter_name: str, product_name: str = "") -> MeterKey | None:
    """Classify one Azure meter name. Returns None if it prices no known kind.

    ``product_name`` scopes the vendor-prefix and token rules of the
    third-party catalogs (`_PRODUCT_RULES`); without it the meter is read as
    an Azure OpenAI-style name.
    """
    rules = _rules_for_product(product_name) if product_name else None
    tokens = _tokenise(meter_name)
    literal = rules.literal_tokens if rules is not None else frozenset()

    deployment: DeploymentType | None = None
    mode = BillingMode.STANDARD
    context = ContextTier.SHORT
    saw_input = saw_output = saw_cached = saw_write = saw_extended = saw_search = False
    unit: PriceKind | None = None
    saw_annotated = saw_first = saw_reference = False
    image_modality = False
    leftover: list[str] = []

    for token in tokens:
        if token in literal:
            leftover.append(token)
        elif token in _DEPLOYMENT_TOKENS:
            deployment = _DEPLOYMENT_TOKENS[token]
        elif token in _MODE_TOKENS:
            mode = _MODE_TOKENS[token]
        elif token in _CONTEXT_TOKENS:
            context = _CONTEXT_TOKENS[token]
        elif rules is not None and token in rules.long_context_tokens:
            context = ContextTier.LONG
        elif token in _CACHED_TOKENS:
            saw_cached = True
        elif token in _WRITE_TOKENS:
            saw_write = True
        elif token in _EXTENDED_TOKENS:
            saw_extended = True
        elif token in _INPUT_TOKENS:
            saw_input = True
        elif token in _OUTPUT_TOKENS:
            saw_output = True
        elif token in _SEARCH_TOKENS:
            saw_search = True
        elif token in _PAGE_TOKENS:
            unit = PriceKind.PAGE
        elif token in _IMAGES_TOKENS:
            unit = PriceKind.IMAGE
        elif token in _MEGAPIXEL_TOKENS:
            unit = PriceKind.MEGAPIXEL
        elif token in _ANNOTATED_TOKENS:
            saw_annotated = True
        elif token in _FIRST_MEGAPIXEL_TOKENS:
            saw_first = True
        elif token in _REFERENCE_TOKENS:
            saw_reference = True
        elif token in _MEGAPIXEL_NOISE:
            continue
        elif (
            leftover
            and leftover[0] in _IMAGE_MODEL_HEADS
            and token in (_IMAGE_MODALITY_TOKENS | _TEXT_MODALITY_TOKENS)
        ):
            # The first token of an image model is its name ("Image 2");
            # a later image/text token is the modality the meter prices.
            image_modality = token in _IMAGE_MODALITY_TOKENS
        elif token in _DROP_TOKENS:
            continue
        else:
            leftover.append(token)

    # The qualifiers are model-name words wherever no unit meter claims them.
    if unit is None:
        if saw_annotated or saw_first or saw_reference:
            return None
    elif (saw_first or saw_reference) and unit is not PriceKind.MEGAPIXEL:
        return None

    if deployment is None:
        # A meter with no deployment marker is Azure's older single-tier
        # naming; those are regional-priced resources unless the product
        # says otherwise.
        deployment = rules.default_deployment if rules is not None else DeploymentType.REGIONAL

    model = _normalise_model(leftover, rules)
    if not model:
        return None

    kind: PriceKind
    if unit is PriceKind.PAGE:
        kind = PriceKind.ANNOTATED_PAGE if saw_annotated else PriceKind.PAGE
    elif unit is PriceKind.MEGAPIXEL:
        if saw_first:
            kind = PriceKind.FIRST_MEGAPIXEL
        elif saw_reference:
            kind = PriceKind.INPUT_MEGAPIXEL
        else:
            kind = PriceKind.MEGAPIXEL
    elif unit is PriceKind.IMAGE:
        kind = PriceKind.IMAGE
    elif saw_search:
        kind = PriceKind.SEARCH_UNIT
    elif saw_cached and saw_write:
        kind = PriceKind.CACHE_WRITE_EXTENDED if saw_extended else PriceKind.CACHE_WRITE
    elif saw_extended:
        # "12hr" on anything but a cache write is a meter we do not model;
        # reading it as a plain rate would shadow the real one.
        return None
    elif saw_cached:
        kind = PriceKind.IMAGE_CACHE_READ if image_modality else PriceKind.CACHE_READ
    elif saw_output:
        kind = PriceKind.IMAGE_OUTPUT if image_modality else PriceKind.OUTPUT
    elif saw_input:
        kind = PriceKind.IMAGE_INPUT if image_modality else PriceKind.INPUT
    elif any(marker in model for marker in _INPUT_ONLY_MARKERS) or (
        rules is not None and rules.flat_rate
    ):
        # Embedding and token-billed rerank meters name no component because
        # there is only one; a flat-rate product's meter prices every token
        # (`parse_catalog` registers it for output as well).
        kind = PriceKind.INPUT
    else:
        return None

    return MeterKey(model=model, kind=kind, deployment=deployment, mode=mode, context=context)


def _unit_divisor(unit_of_measure: str) -> Decimal:
    """Azure quotes per "1M"/"1K"/"1" units; normalise to a single unit."""
    unit = (unit_of_measure or "").strip().upper()
    head = unit.split()[0] if unit else "1"
    if head.endswith("M"):
        head = head[:-1] or "1"
        return Decimal(head) * Decimal(1_000_000)
    if head.endswith("K"):
        head = head[:-1] or "1"
        return Decimal(head) * Decimal(1000)
    try:
        return Decimal(head)
    except Exception:
        return Decimal(1)


def _today() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%d")


def _supersedes(candidate_date: str, incumbent_date: str, as_of: str) -> bool:
    """Whether ``candidate_date`` is the more current of two effective dates.

    Azure's retail feed returns **superseded rows alongside current ones** for
    the same meter AND region. Taking whichever arrived first yields an
    arbitrary, silently-wrong price, so the latest date that has actually taken
    effect wins. Rows dated in the future are announced but not yet billable
    and never win.
    """
    cand_live, inc_live = candidate_date <= as_of, incumbent_date <= as_of
    if cand_live != inc_live:
        return cand_live
    if not cand_live:
        # Both are future-dated: keep the one that starts sooner.
        return candidate_date < incumbent_date
    return candidate_date > incumbent_date


def _keys_for(key: MeterKey, meter_name: str, product_name: str) -> list[MeterKey]:
    """The table entries one parsed meter fills.

    A flat-rate product's meter that names no component prices input and
    output alike, so it is entered under both kinds.
    """
    rules = _rules_for_product(product_name)
    if (
        rules is not None
        and rules.flat_rate
        and key.kind is PriceKind.INPUT
        and not _INPUT_TOKENS.intersection(_tokenise(meter_name))
    ):
        return [key, replace(key, kind=PriceKind.OUTPUT)]
    return [key]


def parse_catalog(
    items: list[dict],
    products: tuple[str, ...] = DEFAULT_PRODUCTS,
    as_of: str | None = None,
) -> tuple[dict[tuple, Meter], ParseReport]:
    """Turn raw Azure retail-price items into a meter table.

    Azure returns one row per meter per region, and — critically — keeps
    superseded prices in the feed. Rows collapse onto the meter key with the
    currently-effective price winning; see `_supersedes`.

    ``as_of`` (``YYYY-MM-DD``) prices the catalog as of a past or future date
    instead of today, which is what makes an upcoming repricing testable.
    """
    as_of = as_of or _today()
    table: dict[tuple, Meter] = {}
    report = ParseReport()

    for item in items:
        product = item.get("productName", "")
        meter_name = item.get("meterName", "")
        if products and not any(product.startswith(p) for p in products):
            continue
        if not meter_name:
            continue
        if _is_skippable(meter_name, product):
            report.skipped += 1
            continue

        key = parse_meter_name(meter_name, product)
        if key is None:
            report.failed.append(meter_name)
            continue

        retail = Decimal(str(item.get("retailPrice", 0)))
        if retail <= 0:
            # Free/zeroed meters carry no pricing signal.
            report.skipped += 1
            continue

        unit_price = retail / _unit_divisor(item.get("unitOfMeasure", "1"))
        effective = (item.get("effectiveStartDate") or "")[:10]
        # A compacted snapshot carries a "regions" list; a raw Azure row
        # carries one "armRegionName". Both are accepted.
        regions = item.get("regions") or [item.get("armRegionName", "") or ""]

        for meter_key in _keys_for(key, meter_name, product):
            table_key = meter_key.as_tuple()
            meter = table.get(table_key)
            if meter is None:
                meter = Meter(
                    key=meter_key,
                    meter_name=meter_name,
                    product_name=product,
                    unit_of_measure=item.get("unitOfMeasure", ""),
                )
                table[table_key] = meter
                report.parsed += 1

            for region in regions:
                region = (region or "").strip().lower()
                previous = meter.region_effective_dates.get(region)
                if previous is None or _supersedes(effective, previous, as_of):
                    meter.region_prices[region] = unit_price
                    meter.region_effective_dates[region] = effective
                else:
                    report.skipped += 1

    return table, report
