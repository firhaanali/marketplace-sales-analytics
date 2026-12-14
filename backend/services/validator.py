from pathlib import Path
from dataclasses import dataclass
from services.parsers.base_parser import get_parser
from config.settings import settings


@dataclass
class ValidationResult:
    valid: bool
    errors: list[str]


def validate_upload(filepath: Path, tipe: str, marketplace: str) -> ValidationResult:
    errors = []

    size_mb = filepath.stat().st_size / (1024 * 1024)
    if size_mb > settings.MAX_UPLOAD_MB:
        errors.append(f"File terlalu besar: {size_mb:.1f} MB (maks {settings.MAX_UPLOAD_MB} MB)")
        return ValidationResult(valid=False, errors=errors)

    if filepath.suffix.lower() not in [".xlsx", ".xls", ".csv"]:
        errors.append("Format file harus .xlsx atau .csv")
        return ValidationResult(valid=False, errors=errors)

    try:
        parser = get_parser(marketplace)
        if tipe == "pesanan":
            errors.extend(parser.validate_order_file(filepath))
        elif tipe == "income":
            errors.extend(parser.validate_income_file(filepath))
        else:
            errors.append(f"Tipe tidak dikenal: {tipe}")
    except ValueError as e:
        errors.append(str(e))

    return ValidationResult(valid=len(errors) == 0, errors=errors)
