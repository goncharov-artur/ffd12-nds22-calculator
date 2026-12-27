"""Command-line interface for ffd12-nds22-calculator."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from .calculator import (
    BatchCorrectionReport,
    CorrectionPair,
    ReceiptCorrectionInput,
    build_correction_pair,
    export_batch_csv,
    export_batch_json,
    load_batch_csv,
    parse_decimal,
    process_batch,
)


def _format_pair_text(pair: CorrectionPair) -> str:
    t1174 = pair.storno.tags["1174"]
    assert isinstance(t1174, dict)
    lines = [
        f"FFD 1.2 Correction Pair ({pair.receipt_id})",
        f"  Amount: {pair.amount:.2f} RUB",
        f"  Old VAT: {pair.old_rate.label} (tag 1199={pair.storno.tags['1199']}) -> {pair.old_vat:.2f} RUB",
        f"  New VAT: {pair.new_rate.label} (tag 1199={pair.correct.tags['1199']}) -> {pair.new_vat:.2f} RUB",
        f"  Delta VAT: {pair.delta_vat:+.2f} RUB",
        f"  Tag 1173 (type): {pair.correction_type_code} ({pair.correction_type_label})",
        f"  Tag 1174 (basis): 1178={t1174['1178']}, 1179={t1174['1179']}",
        f"  Tag 1192 (original FPD): {pair.storno.tags['1192']}",
        f"  1) Storno:  {pair.storno.doc_title_ru} [{pair.storno.doc_type}]",
        f"  2) Correct: {pair.correct.doc_title_ru} [{pair.correct.doc_type}]",
    ]
    return "\n".join(lines)


def _format_batch_text(report: BatchCorrectionReport) -> str:
    lines = [
        f"Source: {report.source}",
        f"Receipts to fix: {report.receipts_count} (FFD 1.2 docs to issue: {report.correction_docs_count})",
        f"Total turnover:  {report.total_amount:.2f} RUB",
        f"Total old VAT:   {report.total_old_vat:.2f} RUB",
        f"Total new VAT:   {report.total_new_vat:.2f} RUB",
        f"Total VAT delta: {report.total_delta_vat:+.2f} RUB",
    ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ffd12-nds22",
        description="Calculate VAT 22% / USN 5-7% deltas and FFD 1.2 correction receipt JSON specs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    calc = sub.add_parser("calc", help="Calculate a single FFD 1.2 correction pair.")
    calc.add_argument("--amount", required=True, help="Gross receipt amount in RUB (e.g. 48000 or 12500.50).")
    calc.add_argument("--old-rate", required=True, help="Old VAT rate: none, 0, 5, 7, 10, 20, 22.")
    calc.add_argument("--new-rate", required=True, help="Target VAT rate: none, 0, 5, 7, 10, 20, 22.")
    calc.add_argument(
        "--date",
        default=dt.date.today().isoformat(),
        help="Original receipt date YYYY-MM-DD or DD.MM.YYYY (tag 1178).",
    )
    calc.add_argument("--fpd", required=True, help="Fiscal sign (FPD) of the original receipt (tag 1192).")
    calc.add_argument("--basis-doc", default="Акт-1", help="Basis document number (tag 1179).")
    calc.add_argument(
        "--correction-type",
        default="self",
        choices=["self", "fns", "0", "1"],
        help="Tag 1173: self (0) or fns (1).",
    )
    calc.add_argument(
        "--operation",
        default="income",
        choices=["income", "return"],
        help="Original receipt operation type.",
    )
    calc.add_argument("--item-name", default="Товар / услуга по исходному чеку", help="Item name (tag 1030).")
    calc.add_argument("--payment", default="electronically", choices=["electronically", "cash"])
    calc.add_argument("--advance", action="store_true", help="Use calculated advance tag 1199 (e.g. 22/122).")
    calc.add_argument("--json", action="store_true", help="Print JSON spec to stdout.")
    calc.add_argument("--json-out", metavar="PATH", help="Save JSON spec to file.")

    batch = sub.add_parser("batch", help="Process a CSV batch of erroneous OFD receipts.")
    batch.add_argument("input_csv", help="Path to CSV with date, fpd, amount, old_rate, new_rate columns.")
    batch.add_argument("--old-rate", help="Fallback old VAT rate if column is absent in CSV.")
    batch.add_argument("--new-rate", help="Fallback new VAT rate if column is absent in CSV.")
    batch.add_argument("--basis-doc", default="Акт-1", help="Fallback tag 1179 basis document.")
    batch.add_argument("--correction-type", default="self", choices=["self", "fns", "0", "1"])
    batch.add_argument("--json", action="store_true", help="Print full batch JSON spec to stdout.")
    batch.add_argument("--json-out", metavar="PATH", help="Save batch FFD 1.2 JSON spec to file.")
    batch.add_argument("--csv-out", metavar="PATH", help="Save UTF-8-SIG summary CSV.")
    batch.add_argument("--delimiter", default=";", help="CSV delimiter for --csv-out (default ';').")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "calc":
        try:
            inp = ReceiptCorrectionInput(
                amount=parse_decimal(args.amount),
                old_rate=args.old_rate,
                new_rate=args.new_rate,
                receipt_date=args.date,
                fpd=args.fpd,
                basis_doc=args.basis_doc,
                correction_type=args.correction_type,
                operation=args.operation,
                item_name=args.item_name,
                payment_type=args.payment,
                is_advance=args.advance,
            )
            pair = build_correction_pair(inp)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        if args.json_out:
            out_path = Path(args.json_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(pair.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if args.json:
            print(json.dumps(pair.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(_format_pair_text(pair))
            if args.json_out:
                print(f"\nJSON spec written to: {args.json_out}")
        return 0

    input_path = Path(args.input_csv)
    if not input_path.is_file():
        print(f"Error: file not found: {input_path}", file=sys.stderr)
        return 1

    try:
        items = load_batch_csv(
            input_path,
            default_old_rate=args.old_rate,
            default_new_rate=args.new_rate,
            default_basis_doc=args.basis_doc,
            default_correction_type=args.correction_type,
        )
        report = process_batch(items, source=str(input_path))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json_out:
        export_batch_json(report, args.json_out)
    if args.csv_out:
        export_batch_csv(report, args.csv_out, delimiter=args.delimiter)

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(_format_batch_text(report))
        if args.json_out:
            print(f"\nJSON spec written to: {args.json_out}")
        if args.csv_out:
            print(f"CSV summary written to: {args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
