"""CLI smoke tests — it is a public surface, so it has to keep working."""

from __future__ import annotations

import pytest

from azure_genai_prices import reset
from azure_genai_prices.cli import main


@pytest.fixture(autouse=True)
def _clean():
    reset()
    yield
    reset()


def test_price_command(capsys):
    assert main(["price", "gpt-5.6-luna", "--input-tokens", "1000000"]) == 0
    out = capsys.readouterr().out
    assert "gpt-5.6-luna" in out
    assert "total" in out


def test_price_command_honours_data_zone(capsys):
    main(["price", "gpt-5.6-luna", "--input-tokens", "1000000", "--deployment", "global"])
    global_out = capsys.readouterr().out
    main(["price", "gpt-5.6-luna", "--input-tokens", "1000000", "--deployment", "data-zone"])
    dz_out = capsys.readouterr().out
    assert global_out != dz_out


def test_models_command(capsys):
    assert main(["models", "--filter", "gpt-5.6"]) == 0
    out = capsys.readouterr().out
    assert "gpt-5.6-luna" in out


def test_coverage_command_exits_zero_when_everything_parsed(capsys):
    assert main(["coverage"]) == 0
    assert "failed:  0" in capsys.readouterr().out


def test_refresh_reports_a_failed_fetch_without_a_traceback(monkeypatch, capsys):
    from azure_genai_prices import cli

    def boom(*_a, **_k):
        raise RuntimeError("Azure retail price API returned 429 for https://example")

    monkeypatch.setattr(cli, "fetch_price_items", boom)
    assert main(["refresh"]) == 1
    assert "error: Azure retail price API returned 429" in capsys.readouterr().err


def _fake_fetch(meter_names):
    def fetch(*_a, **_k):
        return [
            {
                "productName": "Azure OpenAI GPT6",
                "meterName": name,
                "unitOfMeasure": "1M",
                "retailPrice": 1.0,
                "effectiveStartDate": "2026-09-01T00:00:00Z",
                "regions": ["swedencentral"],
            }
            for name in meter_names
        ]

    return fetch


def test_refresh_strict_fails_on_unclassified_meters(monkeypatch, capsys):
    """A scheduled check uses --strict to notice Azure's next naming change."""
    from azure_genai_prices import cli

    monkeypatch.setattr(cli, "fetch_price_items", _fake_fetch(["Totally New Thing Zork"]))
    assert main(["refresh"]) == 0
    assert main(["refresh", "--strict"]) == 2
    assert "Totally New Thing Zork" in capsys.readouterr().err


def test_refresh_strict_passes_when_everything_parsed(monkeypatch):
    from azure_genai_prices import cli

    monkeypatch.setattr(
        cli, "fetch_price_items", _fake_fetch(["6-luna ShortCo Inp Std DZ 1M Tokens"])
    )
    assert main(["refresh", "--strict"]) == 0


def test_version_matches_pyproject():
    import tomllib
    from pathlib import Path

    import azure_genai_prices

    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert azure_genai_prices.__version__ == pyproject["project"]["version"]
