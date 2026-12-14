import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

import pytest  # noqa: E402

from services import pengingat  # noqa: E402
from services.pengingat import WIB  # noqa: E402

CONTOH = [(datetime(2026, 11, 23, 12, 0, tzinfo=WIB), "campaign-siang", "Pengingat 12.00: cek harga campaign."),
          (datetime(2026, 11, 23, 19, 0, tzinfo=WIB), "campaign-malam", "Pengingat 19.00: atur ulang harga campaign.")]


@pytest.fixture(autouse=True)
def _daftar_contoh(monkeypatch):
    # The public profile ships no dated reminders; the rules are tested on a sample list.
    monkeypatch.setattr(pengingat, "DAFTAR", CONTOH)
    pengingat._TERKIRIM.clear()


def test_belum_waktunya_tidak_dikirim():
    assert not any(k == "campaign-siang" for k, _ in pengingat.jatuh_tempo(datetime(2026, 11, 23, 11, 50, tzinfo=WIB)))


def test_tepat_waktu_dikirim_sekali():
    t = datetime(2026, 11, 23, 12, 5, tzinfo=WIB)
    kunci = [k for k, _ in pengingat.jatuh_tempo(t)]
    assert kunci == ["campaign-siang"]
    pengingat.tandai("campaign-siang")
    assert pengingat.jatuh_tempo(t) == []


def test_lewat_jendela_tidak_dikirim():
    t = datetime(2026, 11, 23, 19, 0, tzinfo=WIB) + timedelta(hours=pengingat.JENDELA_JAM, minutes=1)
    assert not any(k == "campaign-malam" for k, _ in pengingat.jatuh_tempo(t))


def test_teks_tanpa_tanda_pisah():
    assert all("—" not in t and "–" not in t for _, _, t in pengingat.DAFTAR)
