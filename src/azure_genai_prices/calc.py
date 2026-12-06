"""Turning usage into a bill."""

from __future__ import annotations

import logging
from decimal import Decimal

from .store import get_table
from .types import DEFAULT_LONG_CONTEXT_THRESHOLD
from .types import BillingMode
from .types import ContextTier
from .types import DeploymentType
from .types import Meter
from .types import ModelNotFound
from .types import Price
from .types import PriceKind
from .types import PriceNotFound
from .types import Usage

logger = logging.getLogger(__name__)


#: Names a deployment commonly goes by that differ from the id the price list
#: uses: the deployment-name spellings of the Foundry catalog ("-4-0" for
#: version 4, "v4.0"), and the bare name of a vendor-prefixed model.
_MODEL_ID_ALIASES: dict[str, str] = {
    "mistral-ocr-4-0": "mistral-ocr-4",
    "mistral-ocr-2503": "mistral-ocr",
    "cohere-rerank-v4.0-pro": "cohere-rerank-v4-pro",
    "cohere-rerank-v4.0-fast": "cohere-rerank-v4-fast",
    "decision-1.1": "microsoft-decision-1.1",
    "decision-1": "microsoft-decision-1",
}


def _canonical(model: str) -> str:
    name = model.strip().lower()
    return _MODEL_ID_ALIASES.get(name, name)


def list_models() -> list[str]:
    """Every model id the loaded snapshot can price."""
    return sorted({key[0] for key in get_table()})


def get_meters(model: str) -> list[Meter]:
    """Every meter known for a model — useful for auditing a surprise."""
    wanted = _canonical(model)
    return [meter for key, meter in get_table().items() if key[0] == wanted]


def _lookup(
    model: str,
    kind: PriceKind,
    deployment: DeploymentType,
    mode: BillingMode,
    context: ContextTier,
) -> Meter | None:
    table = get_table()
    meter = table.get((model, kind.value, deployment.value, mode.value, context.value))
    if meter is not None:
        return meter

    # Azure does not publish a long-context meter for every model (the mini
    # tiers, for instance). Those bill at their single rate regardless of
    # prompt size, so fall back rather than refusing to price the call.
    if context is ContextTier.LONG:
        return table.get((model, kind.value, deployment.value, mode.value, ContextTier.SHORT.value))
    return None


def has_long_context_pricing(
    model: str,
    deployment: DeploymentType = DeploymentType.GLOBAL,
    mode: BillingMode = BillingMode.STANDARD,
) -> bool:
    """Whether Azure meters this model's long-context traffic separately."""
    return (
        _canonical(model),
        PriceKind.INPUT.value,
        deployment.value,
        mode.value,
        ContextTier.LONG.value,
    ) in get_table()


#: Kinds priced per single token; every other kind is priced per unit.
TOKEN_KINDS = frozenset(
    {
        PriceKind.INPUT,
        PriceKind.CACHE_READ,
        PriceKind.CACHE_WRITE,
        PriceKind.CACHE_WRITE_EXTENDED,
        PriceKind.OUTPUT,
        PriceKind.IMAGE_INPUT,
        PriceKind.IMAGE_CACHE_READ,
        PriceKind.IMAGE_OUTPUT,
    }
)


def rate_card(
    model: str,
    deployment: DeploymentType | str = DeploymentType.GLOBAL,
    mode: BillingMode | str = BillingMode.STANDARD,
    region: str | None = None,
) -> list[tuple[Meter, Decimal]]:
    """Every rate ``model`` is billed at on one deployment and mode.

    Returns ``(meter, price)`` pairs ordered by context tier and kind; the
    price is per token for `TOKEN_KINDS` and per unit otherwise. Raises
    `ModelNotFound` for an unknown model and `PriceNotFound` when Azure
    publishes nothing for the deployment and mode.
    """
    deployment = DeploymentType(deployment)
    mode = BillingMode(mode)
    meters = get_meters(model)
    if not meters:
        raise ModelNotFound(f"No Azure meters for model {model!r}")
    order = {kind: i for i, kind in enumerate(PriceKind)}
    chosen = sorted(
        (m for m in meters if m.key.deployment is deployment and m.key.mode is mode),
        key=lambda m: (m.key.context is ContextTier.LONG, order[m.key.kind]),
    )
    if not chosen:
        offered = sorted({f"{m.key.deployment.value}/{m.key.mode.value}" for m in meters})
        raise PriceNotFound(
            f"No {deployment.value} / {mode.value} meters for {model!r}. "
            f"Offered: {', '.join(offered)}"
        )
    return [(meter, meter.price_for(region)) for meter in chosen]


def list_regions(model: str) -> list[str]:
    """Azure regions the loaded snapshot prices ``model`` in."""
    regions: set[str] = set()
    for meter in get_meters(model):
        regions.update(meter.regions)
    return sorted(regions)


def calc_price(
    usage: Usage,
    model: str,
    deployment: DeploymentType | str = DeploymentType.GLOBAL,
    mode: BillingMode | str = BillingMode.STANDARD,
    long_context_threshold: int = DEFAULT_LONG_CONTEXT_THRESHOLD,
    context: ContextTier | str | None = None,
    region: str | None = None,
) -> Price:
    """Price one request.

    The context tier is decided from ``usage.input_tokens`` unless ``context``
    forces it. Azure bills a request that crosses the threshold *wholly* on
    the long-context meters — output included — so the tier is chosen once and
    applied to every component, never mixed.

    ``region`` (an ARM region id such as ``"northeurope"``) is required
    whenever Azure prices the model differently between its data zones — the
    EU/US zones and APAC are up to 9% apart on the same meter. Omitting it
    when the price is unambiguous is fine; omitting it when it is not raises
    `AmbiguousRegionPrice` rather than guessing.
    """
    model_id = _canonical(model)
    deployment = DeploymentType(deployment)
    mode = BillingMode(mode)

    if context is not None:
        tier = ContextTier(context)
    else:
        tier = (
            ContextTier.LONG if usage.input_tokens > long_context_threshold else ContextTier.SHORT
        )

    known = {key[0] for key in get_table()}
    if model_id not in known:
        raise ModelNotFound(
            f"No Azure meters for model {model!r}. Try one of: {', '.join(sorted(known)[:5])}…"
        )

    price = Price(model=model_id, deployment=deployment, mode=mode, context=tier, region=region)

    cached = usage.cache_read_tokens
    uncached = usage.input_tokens - cached

    def rate(kind: PriceKind) -> Meter | None:
        return _lookup(model_id, kind, deployment, mode, tier)

    def charge(meter: Meter, units: int | float | Decimal) -> Decimal:
        cost = Decimal(str(units)) * meter.price_for(region)
        price.meters_used.append(meter.meter_name)
        return cost

    def require(kind: PriceKind, what: str) -> Meter:
        meter = rate(kind)
        if meter is None:
            raise PriceNotFound(
                f"No {deployment.value} / {mode.value} {what} meter for {model!r}"
                + (f" in region {region!r}" if region else "")
                + f". Known meters: {[m.meter_name for m in get_meters(model_id)][:5]}"
            )
        return meter

    if uncached:
        price.input_cost += charge(require(PriceKind.INPUT, "input"), uncached)

    if cached:
        # Falling back to the input rate is correct for a model with no
        # separate cached meter, but a model with NO input meter either means
        # the deployment/mode is wrong — charging nothing would hide that.
        cache_meter = rate(PriceKind.CACHE_READ) or require(PriceKind.INPUT, "cached-input")
        price.input_cost += charge(cache_meter, cached)

    if usage.cache_write_tokens:
        # Only models that meter writes separately (gpt-5.6 and later) charge
        # for them; on everything else a write is included in the input rate
        # and must not be double-billed. Guard against the deployment being
        # wrong entirely, which would otherwise look identical to "free".
        write_meter = rate(PriceKind.CACHE_WRITE)
        if write_meter is not None:
            price.input_cost += charge(write_meter, usage.cache_write_tokens)
        elif rate(PriceKind.INPUT) is None:
            raise PriceNotFound(
                f"No {deployment.value} / {mode.value} meters at all for {model!r}"
                + (f" in region {region!r}" if region else "")
            )

    if usage.output_tokens:
        price.output_cost += charge(require(PriceKind.OUTPUT, "output"), usage.output_tokens)

    if usage.cache_write_extended_tokens:
        # A model without a separate 12-hour meter bills these writes as
        # ordinary ones (or, with no write meter at all, inside input).
        extended = rate(PriceKind.CACHE_WRITE_EXTENDED) or rate(PriceKind.CACHE_WRITE)
        if extended is not None:
            price.input_cost += charge(extended, usage.cache_write_extended_tokens)
        elif rate(PriceKind.INPUT) is None:
            raise PriceNotFound(
                f"No {deployment.value} / {mode.value} meters at all for {model!r}"
                + (f" in region {region!r}" if region else "")
            )

    if usage.search_units:
        price.input_cost += charge(
            require(PriceKind.SEARCH_UNIT, "search-unit"), usage.search_units
        )

    image_cached = usage.image_cache_read_tokens
    image_uncached = usage.image_input_tokens - image_cached
    if image_uncached:
        price.input_cost += charge(require(PriceKind.IMAGE_INPUT, "image-input"), image_uncached)
    if image_cached:
        meter = rate(PriceKind.IMAGE_CACHE_READ) or require(
            PriceKind.IMAGE_INPUT, "cached image-input"
        )
        price.input_cost += charge(meter, image_cached)

    if usage.image_output_tokens:
        # MAI-Image-2 names its image output plain "Output".
        meter = rate(PriceKind.IMAGE_OUTPUT) or require(PriceKind.OUTPUT, "image-output")
        price.output_cost += charge(meter, usage.image_output_tokens)

    first_megapixel = rate(PriceKind.FIRST_MEGAPIXEL)
    if usage.images:
        meter = rate(PriceKind.IMAGE) or first_megapixel
        if meter is None:
            raise PriceNotFound(
                f"No {deployment.value} / {mode.value} per-image meter for {model!r}"
                + (f" in region {region!r}" if region else "")
                + ". Price it from its image tokens or megapixels instead."
            )
        price.output_cost += charge(meter, usage.images)

    if usage.output_megapixels:
        # FLUX.2 [pro] bills the first megapixel of each image on its own
        # meter (charged per image above) and every further megapixel here.
        megapixels = Decimal(str(usage.output_megapixels))
        if first_megapixel is not None:
            if not usage.images:
                raise ValueError(
                    f"{model!r} bills the first megapixel of each image separately; "
                    "pass images= with output_megapixels="
                )
            megapixels = max(megapixels - usage.images, Decimal(0))
        if megapixels:
            price.output_cost += charge(require(PriceKind.MEGAPIXEL, "megapixel"), megapixels)

    if usage.input_megapixels:
        price.input_cost += charge(
            require(PriceKind.INPUT_MEGAPIXEL, "input-megapixel"), usage.input_megapixels
        )

    if usage.pages:
        price.input_cost += charge(require(PriceKind.PAGE, "page"), usage.pages)

    if usage.annotated_pages:
        price.input_cost += charge(
            require(PriceKind.ANNOTATED_PAGE, "annotated-page"), usage.annotated_pages
        )

    return price
