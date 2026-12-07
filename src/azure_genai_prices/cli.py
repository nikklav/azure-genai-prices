"""Command line interface: ``azure-genai-prices <command>``."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from . import __version__
from .calc import TOKEN_KINDS
from .calc import calc_price
from .calc import get_meters
from .calc import list_models
from .calc import rate_card
from .fetch import fetch_price_items
from .store import get_report
from .store import get_source
from .store import load_items
from .types import AzurePricesError
from .types import BillingMode
from .types import DeploymentType
from .types import PriceKind
from .types import Usage


def _cmd_refresh(args: argparse.Namespace) -> int:
    try:
        items = fetch_price_items()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    report = load_items(items, "azure retail api")
    payload = {"fetched_at": datetime.now().isoformat(), "items": items}

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1, sort_keys=True)
        print(f"Wrote {len(items)} meter rows to {args.output}")
    else:
        print(f"Fetched {len(items)} meter rows (not written; pass --output)")

    print(f"Parsed {report.parsed} meters, skipped {report.skipped}")
    if report.failed:
        print(f"Unclassified: {len(report.failed)}", file=sys.stderr)
        for name in sorted(report.failed):
            print(f"  {name}", file=sys.stderr)
        if args.strict:
            return 2
    return 0


def _cmd_price(args: argparse.Namespace) -> int:
    try:
        return _print_price(args)
    except AzurePricesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


_UNIT_LABELS = {
    PriceKind.SEARCH_UNIT: "search unit",
    PriceKind.IMAGE: "image",
    PriceKind.FIRST_MEGAPIXEL: "first megapixel",
    PriceKind.MEGAPIXEL: "megapixel",
    PriceKind.INPUT_MEGAPIXEL: "input megapixel",
    PriceKind.PAGE: "page",
    PriceKind.ANNOTATED_PAGE: "annotated page",
}


def _print_rate_card(model: str, deployment: DeploymentType, mode: BillingMode, region) -> int:
    rows = rate_card(model, deployment, mode, region)
    print(f"model      {rows[0][0].key.model}")
    print(f"deployment {deployment.value}  mode {mode.value}")
    if region:
        print(f"region     {region}")
    for meter, price in rows:
        kind = meter.key.kind
        if kind in TOKEN_KINDS:
            amount = f"${price * 1_000_000:.4f} / 1M tokens"
        else:
            amount = f"${price:.6f} / {_UNIT_LABELS.get(kind, 'unit')}"
        label = f"{kind.value} ({meter.key.context.value})"
        print(f"  {label:32} {amount:28} {meter.meter_name}")
    return 0


def _print_price(args: argparse.Namespace) -> int:
    deployment = DeploymentType(args.deployment.replace("-", "_"))
    mode = BillingMode(args.mode)
    usage = Usage(
        input_tokens=args.input_tokens,
        output_tokens=args.output_tokens,
        cache_read_tokens=args.cached_tokens,
        cache_write_tokens=args.cache_write_tokens,
        image_input_tokens=args.image_input_tokens,
        image_output_tokens=args.image_output_tokens,
        images=args.images,
        output_megapixels=args.megapixels,
        input_megapixels=args.input_megapixels,
        pages=args.pages,
        search_units=args.search_units,
    )
    if usage == Usage():
        # Nothing to price: show what the model is billed at instead.
        return _print_rate_card(args.model, deployment, mode, args.region)

    price = calc_price(
        usage, model=args.model, deployment=deployment, mode=mode, region=args.region
    )
    print(f"model      {price.model}")
    tiers = f"{price.deployment.value}  mode {price.mode.value}"
    print(f"deployment {tiers}  context {price.context.value}")
    if price.region:
        print(f"region     {price.region}")
    print(f"input      ${price.input_cost:.6f}")
    print(f"output     ${price.output_cost:.6f}")
    print(f"total      ${price.total_cost:.6f}")
    print("meters:")
    for meter in price.meters_used:
        print(f"  {meter}")
    return 0


def _cmd_models(args: argparse.Namespace) -> int:
    for model in list_models():
        if args.filter and args.filter.lower() not in model:
            continue
        if args.verbose:
            meters = get_meters(model)
            tiers = sorted({m.key.deployment.value for m in meters})
            varies = sum(1 for m in meters if m.is_region_dependent)
            note = f"  ({varies} region-dependent)" if varies else ""
            print(f"{model:32} {len(meters):3} meters  tiers: {', '.join(tiers)}{note}")
        else:
            print(model)
    return 0


def _cmd_coverage(_args: argparse.Namespace) -> int:
    list_models()  # force a load
    report = get_report()
    print(f"source:  {get_source()}")
    if report is None:
        print("no snapshot loaded")
        return 1
    print(f"parsed:  {report.parsed}")
    print(f"skipped: {report.skipped}")
    print(f"failed:  {len(report.failed)}")
    for name in sorted(report.failed):
        print(f"  {name}")
    return 0 if report.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="azure-genai-prices",
        description="Azure AI Foundry / Azure OpenAI pricing, Data Zone included.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_refresh = sub.add_parser("refresh", help="fetch the live Azure price list")
    p_refresh.add_argument("--output", help="write the snapshot JSON here")
    p_refresh.add_argument(
        "--strict",
        action="store_true",
        help="exit with status 2 if any meter could not be classified",
    )
    p_refresh.set_defaults(func=_cmd_refresh)

    p_price = sub.add_parser(
        "price", help="price a request, or show a model's rates when no usage is given"
    )
    p_price.add_argument("model")
    p_price.add_argument("--input-tokens", type=int, default=0)
    p_price.add_argument("--output-tokens", type=int, default=0)
    p_price.add_argument("--cached-tokens", type=int, default=0)
    p_price.add_argument("--cache-write-tokens", type=int, default=0)
    p_price.add_argument("--image-input-tokens", type=int, default=0)
    p_price.add_argument("--image-output-tokens", type=int, default=0)
    p_price.add_argument("--images", type=int, default=0, help="generated images")
    p_price.add_argument("--megapixels", type=float, default=0, help="output megapixels")
    p_price.add_argument("--input-megapixels", type=float, default=0)
    p_price.add_argument("--pages", type=int, default=0)
    p_price.add_argument("--search-units", type=float, default=0)
    p_price.add_argument(
        "--deployment",
        default="global",
        choices=["global", "data-zone", "data_zone", "regional"],
    )
    p_price.add_argument("--mode", default="standard", choices=[m.value for m in BillingMode])
    p_price.add_argument(
        "--region",
        help="ARM region id (e.g. northeurope). Required when Azure prices the "
        "model differently between data zones.",
    )
    p_price.set_defaults(func=_cmd_price)

    p_models = sub.add_parser("models", help="list priceable models")
    p_models.add_argument("--filter", help="substring match")
    p_models.add_argument("-v", "--verbose", action="store_true")
    p_models.set_defaults(func=_cmd_models)

    p_cov = sub.add_parser("coverage", help="show meter parse coverage")
    p_cov.set_defaults(func=_cmd_coverage)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
