"""Core FFD 1.2 VAT 22% / USN 5-7% correction receipt calculator (stdlib only)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable

KOP = Decimal("0.01")
HUNDRED = Decimal("100")


@dataclass(frozen=True, slots=True)
class VatRateSpec:
    """Official FFD 1.2 tag 1199 metadata for a Russian VAT rate."""

    key: str
    label: str
    percent: Decimal
    tag_1199: int
    advance_tag_1199: int
    atol_code: str
    advance_label: str


VAT_SPECS: dict[str, VatRateSpec] = {
    "none": VatRateSpec("none", "без НДС", Decimal("0"), 6, 6, "none", "без НДС"),
    "0": VatRateSpec("0", "НДС 0%", Decimal("0"), 5, 5, "vat0", "0%"),
    "5": VatRateSpec("5", "НДС 5% (УСН)", Decimal("5"), 7, 9, "vat5", "5/105"),
    "7": VatRateSpec("7", "НДС 7% (УСН)", Decimal("7"), 8, 10, "vat7", "7/107"),
    "10": VatRateSpec("10", "НДС 10%", Decimal("10"), 2, 4, "vat10", "10/110"),
    "20": VatRateSpec("20", "НДС 20%", Decimal("20"), 1, 3, "vat20", "20/120"),
    "22": VatRateSpec("22", "НДС 22%", Decimal("22"), 11, 12, "vat22", "22/122"),
}

_CORRECTION_TYPES = {
    "self": (0, "самостоятельно"),
    "0": (0, "самостоятельно"),
    "самостоятельно": (0, "самостоятельно"),
    "fns": (1, "по предписанию ФНС"),
    "order": (1, "по предписанию ФНС"),
    "1": (1, "по предписанию ФНС"),
    "по предписанию": (1, "по предписанию ФНС"),
    "предписание": (1, "по предписанию ФНС"),
}

_OPERATIONS = {
    "income": "income",
    "sell": "income",
    "приход": "income",
    "return": "return",
    "sell_return": "return",
    "возврат": "return",
    "возврат прихода": "return",
}


def quantize_rub(value: Decimal) -> Decimal:
    """Round a Decimal monetary value to kopecks using standard half-up rounding."""
    return value.quantize(KOP, rounding=ROUND_HALF_UP)


def parse_decimal(value: str | int | float | Decimal) -> Decimal:
    """Parse monetary amount from Russian or standard decimal string into Decimal."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    cleaned = str(value).strip().replace("\u00a0", " ").replace("\u202f", " ").replace("−", "-")
    cleaned = re.sub(r"\s*(?:₽|руб\.?|р\.?)$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace(" ", "").replace(",", ".")
    if not cleaned:
        raise ValueError("Empty monetary amount.")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal amount: {value!r}") from exc


def normalize_vat_rate(raw: str | int | Decimal) -> str:
    """Normalize VAT rate text ('22%', '22/122', 'без НДС', '5', 'vat22') to canonical key."""
    text = str(raw).strip().lower().replace("ё", "е")
    if text in ("none", "без ндс", "без налога", "не облагается", "ндс не облагается"):
        return "none"
    if text.startswith("vat"):
        suffix = text[3:]
        if suffix in VAT_SPECS:
            return suffix
        mapping = {"105": "5", "107": "7", "110": "10", "120": "20", "122": "22"}
        if suffix in mapping:
            return mapping[suffix]
    m = re.fullmatch(r"(?:ндс\s*:?\s*)?(\d{1,2})(?:[.,]0+)?(?:\s*%|\s*/\s*(\d{3}))?", text)
    if m:
        rate = m.group(1)
        denom = m.group(2)
        if denom and int(denom) != 100 + int(rate):
            raise ValueError(f"Inconsistent calculated VAT fraction: {raw!r}")
        if rate in VAT_SPECS:
            return rate
    raise ValueError(f"Unsupported VAT rate: {raw!r}. Expected one of: {', '.join(VAT_SPECS)}")


def normalize_date(raw: str | dt.date) -> dt.date:
    """Parse YYYY-MM-DD or DD.MM.YYYY receipt date."""
    if isinstance(raw, dt.date):
        return raw
    text = str(raw).strip().split()[0]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unsupported date format: {raw!r}. Use YYYY-MM-DD or DD.MM.YYYY.")


def normalize_correction_type(raw: str | int) -> tuple[int, str]:
    key = str(raw).strip().lower()
    if key in _CORRECTION_TYPES:
        return _CORRECTION_TYPES[key]
    raise ValueError(f"Unsupported correction_type: {raw!r}. Use 'self' (0) or 'fns' (1).")


def normalize_operation(raw: str) -> str:
    key = str(raw).strip().lower()
    if key in _OPERATIONS:
        return _OPERATIONS[key]
    raise ValueError(f"Unsupported operation: {raw!r}. Use 'income' or 'return'.")


def calc_vat_included(amount: Decimal | str | int, rate_key: str) -> Decimal:
    """Extract VAT included in gross receipt amount using exact Decimal ROUND_HALF_UP."""
    dec_amount = parse_decimal(amount)
    if dec_amount < 0:
        raise ValueError("Receipt amount cannot be negative.")
    spec = VAT_SPECS[normalize_vat_rate(rate_key)]
    if spec.percent <= 0 or dec_amount == 0:
        return Decimal("0.00")
    raw_vat = dec_amount * spec.percent / (HUNDRED + spec.percent)
    return quantize_rub(raw_vat)


@dataclass(slots=True)
class ReceiptCorrectionInput:
    """Single original receipt requiring VAT rate correction under FFD 1.2."""

    amount: Decimal
    old_rate: str
    new_rate: str
    receipt_date: dt.date
    fpd: str
    basis_doc: str = "Акт-1"
    correction_type: str = "self"  # "self" (0) or "fns" (1)
    operation: str = "income"  # "income" or "return"
    item_name: str = "Товар / услуга по исходному чеку"
    payment_type: str = "electronically"  # "cash" or "electronically"
    is_advance: bool = False
    receipt_id: str = ""

    def __post_init__(self) -> None:
        self.amount = quantize_rub(parse_decimal(self.amount))
        if self.amount <= 0:
            raise ValueError("Receipt amount must be strictly positive.")
        self.old_rate = normalize_vat_rate(self.old_rate)
        self.new_rate = normalize_vat_rate(self.new_rate)
        self.receipt_date = normalize_date(self.receipt_date)
        self.fpd = str(self.fpd).strip()
        if not re.fullmatch(r"\d{1,10}", self.fpd):
            raise ValueError(f"Tag 1192 (FPD of original receipt) must be 1..10 digits, got: {self.fpd!r}")
        self.operation = normalize_operation(self.operation)
        normalize_correction_type(self.correction_type)


@dataclass(slots=True)
class CorrectionReceiptSpec:
    """Single FFD 1.2 correction receipt specification."""

    step: str  # "storno" or "correct"
    doc_type: str  # "sellReturnCorrection" or "sellCorrection"
    doc_title_ru: str
    tag_1054: int  # 1=income, 2=return of income
    amount: Decimal
    vat_rate: VatRateSpec
    vat_amount: Decimal
    tags: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "step": self.step,
            "doc_type": self.doc_type,
            "doc_title_ru": self.doc_title_ru,
            "amount": f"{self.amount:.2f}",
            "vat_rate": self.vat_rate.label,
            "vat_atol_code": self.vat_rate.atol_code,
            "vat_amount": f"{self.vat_amount:.2f}",
            "tags": self.tags,
        }


@dataclass(slots=True)
class CorrectionPair:
    """Pair of FFD 1.2 correction receipts (storno + corrected) with VAT delta."""

    receipt_id: str
    amount: Decimal
    old_rate: VatRateSpec
    new_rate: VatRateSpec
    old_vat: Decimal
    new_vat: Decimal
    delta_vat: Decimal
    correction_type_code: int
    correction_type_label: str
    storno: CorrectionReceiptSpec
    correct: CorrectionReceiptSpec

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "amount": f"{self.amount:.2f}",
            "old_rate": self.old_rate.label,
            "new_rate": self.new_rate.label,
            "old_vat": f"{self.old_vat:.2f}",
            "new_vat": f"{self.new_vat:.2f}",
            "delta_vat": f"{self.delta_vat:.2f}",
            "correction_type": {
                "tag_1173": self.correction_type_code,
                "label": self.correction_type_label,
            },
            "receipts": [self.storno.to_dict(), self.correct.to_dict()],
        }


@dataclass(slots=True)
class BatchCorrectionReport:
    """Aggregated FFD 1.2 batch correction report."""

    source: str
    pairs: list[CorrectionPair]
    receipts_count: int
    correction_docs_count: int
    total_amount: Decimal
    total_old_vat: Decimal
    total_new_vat: Decimal
    total_delta_vat: Decimal

    def to_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "ffd_version": "1.2",
            "receipts_count": self.receipts_count,
            "correction_docs_count": self.correction_docs_count,
            "total_amount": f"{self.total_amount:.2f}",
            "total_old_vat": f"{self.total_old_vat:.2f}",
            "total_new_vat": f"{self.total_new_vat:.2f}",
            "total_delta_vat": f"{self.total_delta_vat:.2f}",
            "pairs": [pair.to_dict() for pair in self.pairs],
        }


def _build_tags(
    inp: ReceiptCorrectionInput,
    tag_1054: int,
    rate_spec: VatRateSpec,
    vat_amount: Decimal,
    corr_code: int,
    corr_label: str,
) -> dict[str, object]:
    tag_1199_code = rate_spec.advance_tag_1199 if inp.is_advance else rate_spec.tag_1199
    tag_1199_text = rate_spec.advance_label if inp.is_advance else rate_spec.label
    pay_tag = "1031" if inp.payment_type == "cash" else "1081"
    return {
        "1054": tag_1054,
        "1020": f"{inp.amount:.2f}",
        pay_tag: f"{inp.amount:.2f}",
        "1173": corr_code,
        "1173_label": corr_label,
        "1174": {
            "1178": inp.receipt_date.strftime("%d.%m.%Y"),
            "1178_iso": inp.receipt_date.isoformat(),
            "1179": inp.basis_doc,
        },
        "1192": inp.fpd,
        "1199": tag_1199_code,
        "1199_label": tag_1199_text,
        "1030": inp.item_name,
        "1200_vat_sum": f"{vat_amount:.2f}",
    }


def build_correction_pair(inp: ReceiptCorrectionInput) -> CorrectionPair:
    """Build the FFD 1.2 storno + corrected receipt pair and exact VAT delta."""
    old_spec = VAT_SPECS[inp.old_rate]
    new_spec = VAT_SPECS[inp.new_rate]
    old_vat = calc_vat_included(inp.amount, inp.old_rate)
    new_vat = calc_vat_included(inp.amount, inp.new_rate)
    delta_vat = quantize_rub(new_vat - old_vat)
    corr_code, corr_label = normalize_correction_type(inp.correction_type)

    if inp.operation == "income":
        storno_doc, storno_title, storno_1054 = "sellReturnCorrection", "Коррекция возврата прихода (сторно)", 2
        correct_doc, correct_title, correct_1054 = "sellCorrection", "Коррекция прихода (верная ставка)", 1
    else:
        storno_doc, storno_title, storno_1054 = "sellCorrection", "Коррекция прихода (сторно возврата)", 1
        correct_doc, correct_title, correct_1054 = "sellReturnCorrection", "Коррекция возврата прихода (верная ставка)", 2

    storno = CorrectionReceiptSpec(
        step="storno",
        doc_type=storno_doc,
        doc_title_ru=storno_title,
        tag_1054=storno_1054,
        amount=inp.amount,
        vat_rate=old_spec,
        vat_amount=old_vat,
        tags=_build_tags(inp, storno_1054, old_spec, old_vat, corr_code, corr_label),
    )
    correct = CorrectionReceiptSpec(
        step="correct",
        doc_type=correct_doc,
        doc_title_ru=correct_title,
        tag_1054=correct_1054,
        amount=inp.amount,
        vat_rate=new_spec,
        vat_amount=new_vat,
        tags=_build_tags(inp, correct_1054, new_spec, new_vat, corr_code, corr_label),
    )

    return CorrectionPair(
        receipt_id=inp.receipt_id or f"FPD-{inp.fpd}",
        amount=inp.amount,
        old_rate=old_spec,
        new_rate=new_spec,
        old_vat=old_vat,
        new_vat=new_vat,
        delta_vat=delta_vat,
        correction_type_code=corr_code,
        correction_type_label=corr_label,
        storno=storno,
        correct=correct,
    )


def process_batch(
    items: Iterable[ReceiptCorrectionInput],
    source: str = "<memory>",
) -> BatchCorrectionReport:
    """Process a batch of erroneous receipts into an aggregated FFD 1.2 report."""
    pairs = [build_correction_pair(item) for item in items]
    total_amount = quantize_rub(sum((p.amount for p in pairs), Decimal("0.00")))
    total_old_vat = quantize_rub(sum((p.old_vat for p in pairs), Decimal("0.00")))
    total_new_vat = quantize_rub(sum((p.new_vat for p in pairs), Decimal("0.00")))
    total_delta_vat = quantize_rub(sum((p.delta_vat for p in pairs), Decimal("0.00")))
    return BatchCorrectionReport(
        source=source,
        pairs=pairs,
        receipts_count=len(pairs),
        correction_docs_count=len(pairs) * 2,
        total_amount=total_amount,
        total_old_vat=total_old_vat,
        total_new_vat=total_new_vat,
        total_delta_vat=total_delta_vat,
    )


_COL_ALIASES: dict[str, tuple[str, ...]] = {
    "receipt_id": ("receipt_id", "id", "fd", "фд", "номер чека", "номер фд"),
    "date": ("date", "receipt_date", "дата", "дата чека", "1178"),
    "fpd": ("fpd", "fp", "фп", "фпд", "1192", "фискальный признак"),
    "amount": ("amount", "sum", "total", "сумма", "сумма чека", "итого", "1020"),
    "old_rate": ("old_rate", "old_vat", "старая ставка", "ставка в чеке", "ставка ндс"),
    "new_rate": ("new_rate", "new_vat", "новая ставка", "верная ставка", "целевая ставка"),
    "basis_doc": ("basis_doc", "doc_num", "основание", "номер акта", "1179"),
    "correction_type": ("correction_type", "type", "тип коррекции", "1173"),
    "operation": ("operation", "op", "операция", "признак расчета", "1054"),
    "item_name": ("item_name", "name", "товар", "наименование", "предмет расчета", "1030"),
    "payment_type": ("payment_type", "payment", "оплата", "вид оплаты"),
}


def _decode_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _detect_delimiter(sample_line: str) -> str:
    counts = {sep: sample_line.count(sep) for sep in (";", "\t", ",")}
    return max(counts, key=counts.__getitem__) if max(counts.values()) > 0 else ";"


def _map_headers(headers: list[str]) -> dict[str, int]:
    normalized = [h.strip().lower().replace("ё", "е") for h in headers]
    mapping: dict[str, int] = {}
    for canonical, aliases in _COL_ALIASES.items():
        for idx, h in enumerate(normalized):
            if h in aliases:
                mapping[canonical] = idx
                break
    return mapping


def load_batch_csv(
    path: str | Path,
    default_old_rate: str | None = None,
    default_new_rate: str | None = None,
    default_basis_doc: str = "Акт-1",
    default_correction_type: str = "self",
) -> list[ReceiptCorrectionInput]:
    """Load erroneous receipts from CSV (UTF-8/CP1251, ';'/','/'\\t') for batch correction."""
    file_path = Path(path)
    text = _decode_bytes(file_path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    first_line = next((ln for ln in text.split("\n") if ln.strip()), "")
    if not first_line:
        return []

    delimiter = _detect_delimiter(first_line)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    if len(rows) < 2:
        return []

    col_map = _map_headers(rows[0])
    for required in ("date", "fpd", "amount"):
        if required not in col_map:
            raise ValueError(f"Missing required column {required!r} in CSV headers: {rows[0]}")

    def cell(row: list[str], key: str, fallback: str = "") -> str:
        idx = col_map.get(key)
        if idx is None or idx >= len(row):
            return fallback
        val = row[idx].strip()
        return val if val else fallback

    items: list[ReceiptCorrectionInput] = []
    for row_num, row in enumerate(rows[1:], start=2):
        old_r = cell(row, "old_rate", default_old_rate or "")
        new_r = cell(row, "new_rate", default_new_rate or "")
        if not old_r or not new_r:
            raise ValueError(f"Row {row_num}: old_rate and new_rate must be present in CSV or CLI defaults.")
        pay_raw = cell(row, "payment_type", "electronically").lower()
        pay = "cash" if pay_raw in ("cash", "нал", "наличные", "наличными") else "electronically"
        items.append(
            ReceiptCorrectionInput(
                receipt_id=cell(row, "receipt_id", f"ROW-{row_num}"),
                amount=parse_decimal(cell(row, "amount")),
                old_rate=old_r,
                new_rate=new_r,
                receipt_date=normalize_date(cell(row, "date")),
                fpd=cell(row, "fpd"),
                basis_doc=cell(row, "basis_doc", default_basis_doc),
                correction_type=cell(row, "correction_type", default_correction_type),
                operation=cell(row, "operation", "income"),
                item_name=cell(row, "item_name", "Товар / услуга по исходному чеку"),
                payment_type=pay,
            )
        )
    return items


def export_batch_json(report: BatchCorrectionReport, out_path: str | Path) -> Path:
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def export_batch_csv(report: BatchCorrectionReport, out_path: str | Path, delimiter: str = ";") -> Path:
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "receipt_id",
        "tag_1178_date",
        "tag_1192_fpd",
        "tag_1173_type",
        "tag_1179_basis",
        "amount_rub",
        "old_rate",
        "old_tag_1199",
        "old_vat_rub",
        "new_rate",
        "new_tag_1199",
        "new_vat_rub",
        "delta_vat_rub",
        "storno_doc",
        "correct_doc",
    ]
    with target.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=delimiter)
        writer.writerow(headers)
        for p in report.pairs:
            t_storno = p.storno.tags
            t_corr = p.correct.tags
            t1174 = t_storno["1174"]
            assert isinstance(t1174, dict)
            writer.writerow(
                [
                    p.receipt_id,
                    t1174["1178"],
                    t_storno["1192"],
                    p.correction_type_code,
                    t1174["1179"],
                    f"{p.amount:.2f}",
                    p.old_rate.label,
                    t_storno["1199"],
                    f"{p.old_vat:.2f}",
                    p.new_rate.label,
                    t_corr["1199"],
                    f"{p.new_vat:.2f}",
                    f"{p.delta_vat:.2f}",
                    p.storno.doc_type,
                    p.correct.doc_type,
                ]
            )
    return target
