import pandas as pd


def compact_error(e: Exception) -> str:
    msg = str(e)

    markers = [
        "\n[SQL:",
        " [SQL:",
        "\n[parameters:",
        " [parameters:",
    ]

    for marker in markers:
        if marker in msg:
            msg = msg.split(marker)[0]

    return msg[:1200]


def clean_str(val) -> str | None:
    if val is None:
        return None

    if isinstance(val, float):
        return None

    s = str(val).strip()
    return s if s and s.lower() not in ("nan", "none", "nat") else None


def to_utc(val):
    if val is None or str(val) == "NaT":
        return None

    try:
        ts = pd.Timestamp(val)

        if pd.isna(ts):
            return None

        if ts.tzinfo is None:
            ts = ts.tz_localize("Asia/Jakarta").tz_convert("UTC")

        return ts.to_pydatetime()

    except Exception:
        return None