"""Meter shapes Azure introduced with gpt-6, Flex, and the image / page catalogs.

Names below are copied verbatim from the retail price list. Each misread here
either invents a junk model id (so the real model prices at its wrong tier)
or files a meter under a neighbour's key, where the newer effective date
silently replaces the right rate.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from azure_genai_prices import AmbiguousRegionPrice
from azure_genai_prices import BillingMode
from azure_genai_prices import ContextTier
from azure_genai_prices import DeploymentType
from azure_genai_prices import PriceKind
from azure_genai_prices import PriceNotFound
from azure_genai_prices import Usage
from azure_genai_prices import calc_price
from azure_genai_prices import get_meters
from azure_genai_prices import load_items
from azure_genai_prices import rate_card
from azure_genai_prices import reset
from azure_genai_prices.cli import main
from azure_genai_prices.meters import parse_catalog
from azure_genai_prices.meters import parse_meter_name

REGION = "swedencentral"


def _row(meter, price, product="Azure OpenAI GPT6", unit="1M", regions=(REGION,)):
    return {
        "productName": product,
        "meterName": meter,
        "unitOfMeasure": unit,
        "retailPrice": price,
        "effectiveStartDate": "2026-09-01T00:00:00Z",
        "regions": list(regions),
    }


class TestGpt6Naming:
    @pytest.mark.parametrize(
        ("meter", "model", "kind", "deployment", "mode", "context"),
        [
            ("6-luna ShortCo Inp Std DZ 1M Tokens", "gpt-6-luna", "input", "data_zone",
             "standard", "short"),
            ("6-luna LongCo Cd Wr Std DZ 1M Tokens", "gpt-6-luna", "cache_write", "data_zone",
             "standard", "long"),
            ("6-luna ShortCo Opt Flex Gl 1M Tokens", "gpt-6-luna", "output", "global",
             "flex", "short"),
            ("6luna ShCo Cd Wr 12hr Dz 1M Tokens", "gpt-6-luna", "cache_write_extended",
             "data_zone", "standard", "short"),
            ("6luna LoCo Cd Wr 12hr Fl Gl 1M Tokens", "gpt-6-luna", "cache_write_extended",
             "global", "flex", "long"),
            ("61sol ShCo Cd Wr 12hr PP Dz 1M Tokens", "gpt-6.1-sol", "cache_write_extended",
             "data_zone", "priority", "short"),
            ("61 terra LongCo Inp Std DZ 1M Tokens", "gpt-6.1-terra", "input", "data_zone",
             "standard", "long"),
            ("6.2-astra LoCo Cd Inp Std DZ 1M Tokens", "gpt-6.2-astra", "cache_read",
             "data_zone", "standard", "long"),
            ("6.2 astra ShCo Cd Wr 12hr Dz 1M Tokens", "gpt-6.2-astra", "cache_write_extended",
             "data_zone", "standard", "short"),
        ],
    )  # fmt: skip
    def test_spellings(self, meter, model, kind, deployment, mode, context):
        key = parse_meter_name(meter, "Azure OpenAI GPT6")
        assert key is not None, meter
        assert key.as_tuple() == (model, kind, deployment, mode, context)

    @pytest.mark.parametrize(
        ("meter", "model", "kind", "mode"),
        [
            ("56luna ShCo CdWr12h Dz 1M Tokens", "gpt-5.6-luna", "cache_write_extended",
             "standard"),
            ("54 mini Inp Flex Gl 1M Tokens", "gpt-5.4-mini", "input", "flex"),
            ("55 LongCo inp Flex Gl 1M Tokens", "gpt-5.5", "input", "flex"),
        ],
    )  # fmt: skip
    def test_glued_gpt5_spellings(self, meter, model, kind, mode):
        key = parse_meter_name(meter, "Azure OpenAI GPT5")
        assert (key.model, key.kind.value, key.mode.value) == (model, kind, mode)

    def test_rg_is_regional(self):
        key = parse_meter_name("56 sol ShortCo Inp Std Rg 1M Tokens", "Azure OpenAI GPT5")
        assert key.model == "gpt-5.6-sol"
        assert key.deployment is DeploymentType.REGIONAL

    @pytest.mark.parametrize(
        ("meter", "model"),
        [("gpt-35-turbo-16k Inp regnl Tokens", "gpt-35-turbo-16k"), ("gpt 4o Inp glbl", "gpt-4o")],
    )
    def test_older_glued_ids_are_untouched(self, meter, model):
        """Only gpt-5 and later spell 5.4 as "54"; "35" stays gpt-35."""
        assert parse_meter_name(meter, "Azure OpenAI").model == model

    def test_extended_write_never_replaces_the_default_write(self):
        """The 12-hour meter is dated later; on one key it would win."""
        catalog = [
            _row("6-luna ShortCo Cd Wr Std DZ 1M Tokens", 0.15),
            {**_row("6luna ShCo Cd Wr 12hr Dz 1M Tokens", 0.3),
             "effectiveStartDate": "2026-11-01T00:00:00Z"},
        ]  # fmt: skip
        table, report = parse_catalog(catalog, as_of="2026-12-01")
        assert report.failed == []
        write = table[("gpt-6-luna", "cache_write", "data_zone", "standard", "short")]
        extended = table[("gpt-6-luna", "cache_write_extended", "data_zone", "standard", "short")]
        assert write.unit_price * 1_000_000 == Decimal("0.15")
        assert extended.unit_price * 1_000_000 == Decimal("0.3")


class TestImageMeters:
    @pytest.mark.parametrize(
        ("meter", "product", "model", "kind"),
        [
            ("gpt img 1.5 in txt DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-1.5", "input"),
            ("gpt img 1.5 in cd img DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-1.5",
             "image_cache_read"),
            ("gpt img 1.5 out img DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-1.5",
             "image_output"),
            ("gpt img 1.5 out txt DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-1.5", "output"),
            ("Image 2 img opt DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-2", "image_output"),
            ("gpt-image-1-inp-cached-img-dzone Tokens", "Azure OpenAI Media", "gpt-image-1",
             "image_cache_read"),
            ("Image 2 txt cd inp DZ 1M Tokens", "Azure OpenAI Media", "gpt-image-2",
             "cache_read"),
            ("Image 2.6 Image Input DZ 1M Tokens", "MAI Models", "mai-image-2.6", "image_input"),
            ("Image 2.6 Text Input DZ 1M Tokens", "MAI Models", "mai-image-2.6", "input"),
            ("Image 2.6 Flash Image Output DZ 1M Tokens", "MAI Models", "mai-image-2.6-flash",
             "image_output"),
            ("Img 2.6 Flash Text In Glbl 1M Tokens", "MAI Models", "mai-image-2.6-flash",
             "input"),
            ("Image 2 Output DZ Tokens", "MAI Models", "mai-image-2", "output"),
        ],
    )  # fmt: skip
    def test_modality(self, meter, product, model, kind):
        key = parse_meter_name(meter, product)
        assert (key.model, key.kind.value) == (model, kind)

    def test_audio_text_meters_keep_their_ids(self):
        """ "txt" is a modality only on image models; the audio meters use it
        to name distinct models."""
        key = parse_meter_name("gpt aud 1.5 txt inp Dz 1M Tokens", "Azure OpenAI Media")
        assert key.model == "aud-1.5-txt"

    @pytest.mark.parametrize(
        ("meter", "model", "kind", "deployment"),
        [
            ("Flux 2 Pro Initial MP DZ Megapixel", "flux.2-pro", "first_megapixel", "data_zone"),
            ("Flux 2 Pro MP DZone Megapixel", "flux.2-pro", "megapixel", "data_zone"),
            ("Flux 2 Pro Ref Dzone Megapixel", "flux.2-pro", "input_megapixel", "data_zone"),
            ("Flux 2 Ref MP Megapixel", "flux.2-pro", "input_megapixel", "global"),
            ("Flux 2 Pro MP Megapixel", "flux.2-pro", "megapixel", "global"),
            ("Flex DZone Megapixel", "flux.2-flex", "megapixel", "data_zone"),
            ("Flux 1.1 Pro Dzone Images", "flux-1.1-pro", "image", "data_zone"),
            ("Kontext Pro regnl Images", "flux.1-kontext-pro", "image", "regional"),
        ],
    )
    def test_flux(self, meter, model, kind, deployment):
        key = parse_meter_name(meter, "Azure BFL Flux Models")
        assert (key.model, key.kind.value, key.deployment.value) == (model, kind, deployment)
        assert key.mode is BillingMode.STANDARD


class TestFirstPartyAndOtherCatalogs:
    def test_decision_flat_rate_prices_input_and_output(self):
        table, report = parse_catalog(
            [_row("Decision 1.1 DZ 1M Tokens", 0.05, product="Microsoft Decision Models")]
        )
        assert report.failed == []
        for kind in ("input", "output"):
            meter = table[("microsoft-decision-1.1", kind, "data_zone", "standard", "short")]
            assert meter.unit_price * 1_000_000 == Decimal("0.05")

    def test_rerank_v5_is_token_billed(self):
        key = parse_meter_name("Rerank V5 Pro DZ 1M Tokens", "Cohere Models")
        assert (key.model, key.kind) == ("cohere-rerank-v5-pro", PriceKind.INPUT)

    @pytest.mark.parametrize(
        ("meter", "product"),
        [
            ("- 1M Tokens", "MAI Models"),
            ("MAI code 2 flash SFT Dz 1M Tokens", "MAI Models"),
            ("MAI code 2 flash Host Gl Unit", "MAI Models"),
            ("MAI-Transcribe-2 AzSp Audio", "MAI Models"),
            ("Web Grounding Calls", "MAI Models"),
            ("GPT OSS 120b Prefill Dz 1M Tokens", "Azure OpenAI OSS Models"),
            ("GPT OSS 120b Sample Dz 1M Tokens", "Azure OpenAI OSS Models"),
            ("GPT OSS 120b Train Dz 1M Tokens", "Azure OpenAI OSS Models"),
            ("gpt-transcribe Dz Unit", "Azure OpenAI Media"),
        ],
    )
    def test_non_inference_meters_are_skipped_not_failed(self, meter, product):
        _table, report = parse_catalog([_row(meter, 1.0, product=product)])
        assert report.failed == []
        assert report.parsed == 0

    def test_token_billed_transcription_is_still_priced(self):
        key = parse_meter_name("gpt-4o-mini-transcribe-txt-inp-dz Tokens", "Azure OpenAI")
        assert key is not None
        assert key.kind is PriceKind.INPUT


CATALOG = [
    # gpt-6-luna, EU data zone
    _row("6-luna ShortCo Inp Std DZ 1M Tokens", 0.12),
    _row("6-luna ShortCo Cd Inp Std DZ 1M Tokens", 0.012),
    _row("6-luna ShortCo Cd Wr Std DZ 1M Tokens", 0.15),
    _row("6luna ShCo Cd Wr 12hr Dz 1M Tokens", 0.3),
    _row("6-luna ShortCo Opt Std DZ 1M Tokens", 0.6),
    _row("6-luna LongCo Inp Std DZ 1M Tokens", 0.24),
    # gpt-image-1.5
    _row("gpt img 1.5 in txt DZ 1M Tokens", 5.5, product="Azure OpenAI Media"),
    _row("gpt img 1.5 in img DZ 1M Tokens", 8.8, product="Azure OpenAI Media"),
    _row("gpt img 1.5 in cd img DZ 1M Tokens", 2.2, product="Azure OpenAI Media"),
    _row("gpt img 1.5 out img DZ 1M Tokens", 35.2, product="Azure OpenAI Media"),
    # MAI-Image-2: one plain output meter
    _row("Image 2 Text Input DZ Tokens", 0.0055, product="MAI Models", unit="1K"),
    _row("Image 2 Output DZ Tokens", 0.0363, product="MAI Models", unit="1K"),
    # FLUX
    _row("Flux 2 Pro Initial MP DZ Megapixel", 0.033, product="Azure BFL Flux Models", unit="1"),
    _row("Flux 2 Pro MP DZone Megapixel", 0.0165, product="Azure BFL Flux Models", unit="1"),
    _row("Flux 2 Pro Ref Dzone Megapixel", 0.0165, product="Azure BFL Flux Models", unit="1"),
    _row("Flex DZone Megapixel", 0.055, product="Azure BFL Flux Models", unit="1"),
    _row("Flux 1.1 Pro Dzone Images", 44.0, product="Azure BFL Flux Models", unit="1K"),
    # pages
    _row("OCR 4 DZ Pages", 4.4, product="Azure Mistral Models", unit="1K"),
    _row("OCR 4 annot DZ Pages", 5.5, product="Azure Mistral Models", unit="1K"),
    # Decision, flat rate
    _row("Decision 1.1 DZ 1M Tokens", 0.05, product="Microsoft Decision Models"),
    # rerank v4 by deployment name
    _row("Rerank v4 Pro DZ Search", 2.75, product="Cohere Models", unit="1K"),
    # a meter priced apart only in Azure Government
    _row("5.4 nano Inp Dz 1M Tokens", 0.22, product="Azure OpenAI GPT5",
         regions=("swedencentral", "eastus")),
    _row("5.4 nano Inp Dz 1M Tokens", 0.275, product="Azure OpenAI GPT5",
         regions=("usgovvirginia",)),
]  # fmt: skip


@pytest.fixture
def catalog():
    load_items(CATALOG, "test")
    yield
    reset()


def _dz(usage, model):
    return calc_price(usage, model, DeploymentType.DATA_ZONE, region=REGION)


@pytest.mark.usefixtures("catalog")
class TestPricing:
    def test_gpt6_luna_tokens(self):
        price = _dz(
            Usage(
                input_tokens=200_000,
                cache_read_tokens=80_000,
                cache_write_tokens=10_000,
                output_tokens=100_000,
            ),
            "gpt-6-luna",
        )
        # 120k @ 0.12 + 80k @ 0.012 + 10k @ 0.15 + 100k @ 0.6
        assert price.total_cost == Decimal("0.07686")

    def test_gpt6_luna_long_prompt_bills_on_the_long_meter(self):
        price = _dz(Usage(input_tokens=1_000_000), "gpt-6-luna")
        assert price.total_cost == Decimal("0.24")

    def test_extended_cache_write_uses_the_12_hour_meter(self):
        price = _dz(Usage(cache_write_extended_tokens=1_000_000), "gpt-6-luna")
        assert price.total_cost == Decimal("0.3")

    def test_extended_write_falls_back_to_the_default_write(self):
        load_items([_row("6-luna ShortCo Cd Wr Std DZ 1M Tokens", 0.15)], "test")
        price = _dz(Usage(cache_write_extended_tokens=1_000_000), "gpt-6-luna")
        assert price.total_cost == Decimal("0.15")

    def test_gpt_image_text_and_image_tokens(self):
        price = _dz(
            Usage(
                input_tokens=1_000,
                image_input_tokens=10_000,
                image_cache_read_tokens=4_000,
                image_output_tokens=4_000,
            ),
            "gpt-image-1.5",
        )
        # 1k text @ 5.5 + 6k img @ 8.8 + 4k cached img @ 2.2 + 4k out img @ 35.2
        assert price.input_cost == Decimal("0.0671")
        assert price.output_cost == Decimal("0.1408")

    def test_image_output_falls_back_to_plain_output(self):
        price = _dz(Usage(image_output_tokens=1_000_000), "mai-image-2")
        assert price.output_cost == Decimal("36.3")

    def test_flux2_pro_first_and_further_megapixels(self):
        # 2 images of 2 MP each + one 1 MP reference image:
        # 2 x 0.033 + 2 further MP x 0.0165 + 1 x 0.0165
        price = _dz(Usage(images=2, output_megapixels=4, input_megapixels=1), "flux.2-pro")
        assert price.total_cost == Decimal("0.1155")

    def test_flux2_pro_needs_the_image_count(self):
        with pytest.raises(ValueError, match="images="):
            _dz(Usage(output_megapixels=4), "flux.2-pro")

    def test_flux2_flex_is_per_megapixel_only(self):
        assert _dz(Usage(output_megapixels=2), "flux.2-flex").total_cost == Decimal("0.110")

    def test_per_image(self):
        assert _dz(Usage(images=3), "flux-1.1-pro").total_cost == Decimal("0.132")

    def test_per_image_on_a_token_billed_model_raises(self):
        with pytest.raises(PriceNotFound):
            _dz(Usage(images=1), "gpt-image-1.5")

    def test_pages(self):
        price = _dz(Usage(pages=1000, annotated_pages=100), "mistral-ocr-4-0")
        assert price.model == "mistral-ocr-4"
        assert price.total_cost == Decimal("4.95")

    def test_decision_flat_rate(self):
        price = _dz(Usage(input_tokens=1_000_000, output_tokens=1_000_000), "decision-1.1")
        assert price.total_cost == Decimal("0.10")

    def test_rerank_by_deployment_name(self):
        price = _dz(Usage(search_units=1000), "cohere-rerank-v4.0-pro")
        assert price.total_cost == Decimal("2.75")

    def test_government_regions_do_not_make_a_public_price_ambiguous(self):
        price = calc_price(Usage(input_tokens=1_000_000), "gpt-5.4-nano", DeploymentType.DATA_ZONE)
        assert price.total_cost == Decimal("0.22")
        gov = calc_price(
            Usage(input_tokens=1_000_000),
            "gpt-5.4-nano",
            DeploymentType.DATA_ZONE,
            region="usgovvirginia",
        )
        assert gov.total_cost == Decimal("0.275")

    def test_a_real_public_split_still_raises(self):
        load_items(
            [
                _row("5.4 nano Inp Dz 1M Tokens", 0.22, product="Azure OpenAI GPT5"),
                _row("5.4 nano Inp Dz 1M Tokens", 0.24, product="Azure OpenAI GPT5",
                     regions=("japaneast",)),
            ],
            "test",
        )  # fmt: skip
        with pytest.raises(AmbiguousRegionPrice):
            calc_price(Usage(input_tokens=1), "gpt-5.4-nano", DeploymentType.DATA_ZONE)

    def test_rate_card(self):
        rows = rate_card("gpt-6-luna", DeploymentType.DATA_ZONE, region=REGION)
        kinds = [(m.key.kind, m.key.context) for m, _ in rows]
        assert kinds[0] == (PriceKind.INPUT, ContextTier.SHORT)
        assert kinds[-1] == (PriceKind.INPUT, ContextTier.LONG)
        assert len(rows) == len(get_meters("gpt-6-luna"))

    def test_rate_card_for_an_unoffered_mode_raises(self):
        with pytest.raises(PriceNotFound, match="data_zone/standard"):
            rate_card("gpt-6-luna", DeploymentType.GLOBAL)


@pytest.mark.usefixtures("catalog")
def test_cli_prints_the_rate_card_when_no_usage_is_given(capsys):
    code = main(["price", "gpt-6-luna", "--deployment", "data-zone", "--region", REGION])
    out = capsys.readouterr().out
    assert code == 0
    assert "$0.1200 / 1M tokens" in out
    assert "cache_write_extended (short)" in out


@pytest.mark.usefixtures("catalog")
def test_cli_prices_pages(capsys):
    main(["price", "mistral-ocr-4-0", "--pages", "1000", "--deployment", "data-zone"])
    assert "total      $4.400000" in capsys.readouterr().out
