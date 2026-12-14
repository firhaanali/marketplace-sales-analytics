from datetime import datetime, timezone, timedelta


def bulanLabel_py(bulan: str | None) -> str:
    if not bulan:
        return "-"
    try:
        y, m = bulan.split("-")
        names = ["Jan","Feb","Mar","Apr","Mei","Jun","Jul","Agu","Sep","Okt","Nov","Des"]
        return f"{names[int(m) - 1]} {y}"
    except Exception:
        return bulan

def _prev_month_str(ref: datetime | None = None) -> str:
    now = ref or datetime.now(timezone.utc)
    first = now.replace(day=1)
    last_prev = first - timedelta(days=1)
    return last_prev.strftime("%Y-%m")
