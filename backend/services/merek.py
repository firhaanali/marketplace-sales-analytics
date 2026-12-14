"""The shop's brand word in marketplace titles (config/profil.AWALAN_JUDUL), stripped in one place.

Seven features used to remove "TOKO CONTOH" by hand, some only at the start, some anywhere, some with one kind of
apostrophe. Real titles use both ' and ’, and the word is in capitals.
"""
from __future__ import annotations

import re

from config.profil import AWALAN_JUDUL

_POLA = re.compile(r"\s*(?:" + "|".join(re.escape(a) for a in AWALAN_JUDUL) + r")\s*", re.IGNORECASE) \
    if AWALAN_JUDUL else None


def buang_merek(teks: str | None) -> str:
    """'TOKO CONTOH Azalea | Setelan' -> 'Azalea | Setelan'. Removes the brand wherever it appears."""
    s = teks or ""
    return (_POLA.sub(" ", s) if _POLA else s).strip()


def nama_model(judul: str | None) -> str:
    """Model name: the part before the first '|' without the brand ('TOKO CONTOH Magnolia | Kemeja' -> 'Magnolia')."""
    return buang_merek((judul or "").split("|")[0])
