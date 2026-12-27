"""Exact Decimal FFD 1.2 VAT 22% / USN 5-7% correction receipt calculator."""

from .calculator import (
    VAT_SPECS,
    BatchCorrectionReport,
    CorrectionPair,
    CorrectionReceiptSpec,
    ReceiptCorrectionInput,
    VatRateSpec,
    build_correction_pair,
    calc_vat_included,
    export_batch_csv,
    export_batch_json,
    load_batch_csv,
    normalize_vat_rate,
    process_batch,
)

__all__ = [
    "VAT_SPECS",
    "BatchCorrectionReport",
    "CorrectionPair",
    "CorrectionReceiptSpec",
    "ReceiptCorrectionInput",
    "VatRateSpec",
    "build_correction_pair",
    "calc_vat_included",
    "export_batch_csv",
    "export_batch_json",
    "load_batch_csv",
    "normalize_vat_rate",
    "process_batch",
]
__version__ = "0.1.0"
