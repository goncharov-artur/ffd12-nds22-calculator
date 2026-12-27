"""Tests for ffd12-nds22-calculator."""

from __future__ import annotations

import csv
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest

from ffd12_nds22 import (
    ReceiptCorrectionInput,
    build_correction_pair,
    calc_vat_included,
    export_batch_csv,
    export_batch_json,
    load_batch_csv,
    normalize_vat_rate,
    process_batch,
)
from ffd12_nds22.cli import main as cli_main

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_exact_decimal_vat_extraction_and_half_up_rounding() -> None:
    assert calc_vat_included("48000", "20") == Decimal("8000.00")
    assert calc_vat_included("48000", "22") == Decimal("8655.74")
    assert calc_vat_included("21000", "5") == Decimal("1000.00")
    assert calc_vat_included("10700", "7") == Decimal("700.00")
    assert calc_vat_included("15000", "none") == Decimal("0.00")
    assert calc_vat_included("15000", "0") == Decimal("0.00")
    # 0.525 * 5 / 105 = 0.025 -> ROUND_HALF_UP must produce 0.03 (not banker's 0.02)
    assert calc_vat_included("0.525", "5") == Decimal("0.03")


def test_vat_rate_normalization() -> None:
    assert normalize_vat_rate("22%") == "22"
    assert normalize_vat_rate("22/122") == "22"
    assert normalize_vat_rate("vat22") == "22"
    assert normalize_vat_rate("НДС 5%") == "5"
    assert normalize_vat_rate("7/107") == "7"
    assert normalize_vat_rate("без НДС") == "none"
    with pytest.raises(ValueError):
        normalize_vat_rate("22/120")
    with pytest.raises(ValueError):
        normalize_vat_rate("18%")


def test_build_correction_pair_income_20_to_22() -> None:
    inp = ReceiptCorrectionInput(
        receipt_id="FD-10421",
        amount=Decimal("48000.00"),
        old_rate="20%",
        new_rate="22%",
        receipt_date=dt.date(2027, 1, 12),
        fpd="3849102941",
        basis_doc="Акт-01/2027",
        correction_type="self",
        operation="income",
    )
    pair = build_correction_pair(inp)
    assert pair.old_vat == Decimal("8000.00")
    assert pair.new_vat == Decimal("8655.74")
    assert pair.delta_vat == Decimal("655.74")

    assert pair.storno.doc_type == "sellReturnCorrection"
    assert pair.storno.tag_1054 == 2
    assert pair.storno.tags["1173"] == 0
    assert pair.storno.tags["1174"] == {
        "1178": "12.01.2027",
        "1178_iso": "2027-01-12",
        "1179": "Акт-01/2027",
    }
    assert pair.storno.tags["1192"] == "3849102941"
    assert pair.storno.tags["1199"] == 1  # old 20%

    assert pair.correct.doc_type == "sellCorrection"
    assert pair.correct.tag_1054 == 1
    assert pair.correct.tags["1199"] == 11  # new 22%
    assert pair.correct.tags["1192"] == "3849102941"
    assert pair.correct.tags["1200_vat_sum"] == "8655.74"


def test_build_correction_pair_return_and_advance_tags() -> None:
    inp = ReceiptCorrectionInput(
        amount=Decimal("12200.00"),
        old_rate="5%",
        new_rate="22%",
        receipt_date="14.01.2027",
        fpd="3849104505",
        basis_doc="Требование-77/2027",
        correction_type="fns",
        operation="return",
        payment_type="cash",
        is_advance=True,
    )
    pair = build_correction_pair(inp)
    assert pair.correction_type_code == 1
    assert pair.storno.doc_type == "sellCorrection"
    assert pair.correct.doc_type == "sellReturnCorrection"
    assert pair.storno.tags["1199"] == 9  # 5/105 advance
    assert pair.correct.tags["1199"] == 12  # 22/122 advance
    assert "1031" in pair.correct.tags


def test_invalid_inputs_rejected() -> None:
    with pytest.raises(ValueError):
        ReceiptCorrectionInput(
            amount=Decimal("-100"),
            old_rate="20",
            new_rate="22",
            receipt_date="2027-01-12",
            fpd="12345",
        )
    with pytest.raises(ValueError):
        ReceiptCorrectionInput(
            amount=Decimal("1000"),
            old_rate="20",
            new_rate="22",
            receipt_date="2027-01-12",
            fpd="ABC-999",
        )


def test_batch_csv_load_process_and_exports(tmp_path: Path) -> None:
    sample_csv = REPO_ROOT / "examples" / "ofd_errors_sample.csv"
    items = load_batch_csv(sample_csv)
    assert len(items) == 4

    report = process_batch(items, source=str(sample_csv))
    assert report.receipts_count == 4
    assert report.correction_docs_count == 8
    assert report.total_amount == Decimal("91900.00")
    # Row 1: 8000.00 -> 8655.74 (+655.74)
    # Row 2: 0.00 -> 1000.00 (+1000.00)
    # Row 3: 509.52 -> 700.00 (+190.48)
    # Row 4: 2033.33 -> 2200.00 (+166.67)
    assert report.total_old_vat == Decimal("10542.85")
    assert report.total_new_vat == Decimal("12555.74")
    assert report.total_delta_vat == Decimal("2012.89")

    json_out = export_batch_json(report, tmp_path / "specs.json")
    csv_out = export_batch_csv(report, tmp_path / "summary.csv")

    parsed_json = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed_json["ffd_version"] == "1.2"
    assert len(parsed_json["pairs"]) == 4
    assert parsed_json["total_delta_vat"] == "2012.89"

    with csv_out.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter=";"))
    assert len(rows) == 4
    assert rows[0]["new_tag_1199"] == "11"
    assert rows[1]["new_tag_1199"] == "7"
    assert rows[2]["new_tag_1199"] == "8"
    assert rows[3]["tag_1173_type"] == "1"


def test_cli_calc_and_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(
        [
            "calc",
            "--amount",
            "48000",
            "--old-rate",
            "20",
            "--new-rate",
            "22",
            "--date",
            "2027-01-12",
            "--fpd",
            "3849102941",
            "--basis-doc",
            "Акт-01/2027",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["delta_vat"] == "655.74"
    assert payload["receipts"][0]["tags"]["1192"] == "3849102941"
    assert payload["receipts"][1]["tags"]["1199"] == 11

    out_json = tmp_path / "batch.json"
    out_csv = tmp_path / "batch.csv"
    rc_batch = cli_main(
        [
            "batch",
            str(REPO_ROOT / "examples" / "ofd_errors_sample.csv"),
            "--json-out",
            str(out_json),
            "--csv-out",
            str(out_csv),
        ]
    )
    assert rc_batch == 0
    out_text = capsys.readouterr().out
    assert "2012.89" in out_text
    assert out_json.is_file()
    assert out_csv.is_file()
