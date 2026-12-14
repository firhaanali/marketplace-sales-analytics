from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services import audit_mingguan  # noqa: E402
from services.audit_mingguan import (  # noqa: E402
    MAX_TELEGRAM_CHARS,
    WIB,
    hitung_ringkas,
    run_weekly_audit_if_due,
    susun_pesan,
)


def _sample_check(key: str, status: str, value: int, title: str, note: str) -> dict:
    return {
        "kunci": key,
        "judul": title,
        "status": status,
        "nilai": value,
        "catatan": note,
    }


def test_hitung_ringkas_aggregates_ok_and_peringatan():
    cek = [
        _sample_check("c1", "ok", 0, "Cek 1", "Aman"),
        _sample_check("c2", "peringatan", 3, "Cek 2", "Ada 3 anomali"),
        _sample_check("c3", "ok", 0, "Cek 3", "Aman"),
        _sample_check("c4", "peringatan", 1, "Cek 4", "Ada 1 selisih"),
    ]
    assert hitung_ringkas(cek) == {"ok": 2, "peringatan": 2}
    assert hitung_ringkas([]) == {"ok": 0, "peringatan": 0}


def test_susun_pesan_semua_ok_single_line():
    cek = [
        _sample_check("fee_positif", "ok", 0, "Fee bertanda positif", "Aman"),
        _sample_check("dup_key", "ok", 0, "Duplikat order_item_key", "Aman"),
    ]
    hasil = {
        "diperiksa_at": "2026-11-03T10:05:00+07:00",
        "cek": cek,
        "ringkas": hitung_ringkas(cek),
    }
    pesan = susun_pesan(hasil)
    assert "\n" not in pesan
    assert "semua ok" in pesan.lower()
    assert "2 cek lolos" in pesan
    assert len(pesan) <= MAX_TELEGRAM_CHARS


def test_susun_pesan_warnings_first_and_only_warnings_detailed():
    cek = [
        _sample_check("aman_satu", "ok", 0, "Judul Aman Satu", "Catatan aman satu"),
        _sample_check("warn_satu", "peringatan", 4, "Fee bertanda positif", "4 baris salah tanda"),
        _sample_check("aman_dua", "ok", 0, "Judul Aman Dua", "Catatan aman dua"),
        _sample_check("warn_dua", "peringatan", 2, "SKU gudang minus", "2 SKU minus"),
    ]
    hasil = {
        "diperiksa_at": "2026-11-03T10:15:00+07:00",
        "cek": cek,
        "ringkas": hitung_ringkas(cek),
    }
    pesan = susun_pesan(hasil)
    lines = pesan.splitlines()
    assert "2 peringatan, 2 ok" in lines[0]
    assert "Fee bertanda positif" in pesan
    assert "SKU gudang minus" in pesan
    assert pesan.index("Fee bertanda positif") < pesan.index("SKU gudang minus")
    # Passing items must not be listed in detail
    assert "Judul Aman Satu" not in pesan
    assert "Judul Aman Dua" not in pesan
    assert len(pesan) <= MAX_TELEGRAM_CHARS


def test_susun_pesan_respects_3500_char_limit_and_sanitizes_markdown():
    cek = [
        _sample_check(
            f"warn_{i}",
            "peringatan",
            i + 1,
            f"Judul_[Rusak]*{i}",
            "Catatan panjang dengan `backtick` dan [kurung] " + ("x" * 160),
        )
        for i in range(40)
    ]
    hasil = {
        "diperiksa_at": "2026-11-03T10:30:00+07:00",
        "cek": cek,
        "ringkas": hitung_ringkas(cek),
    }
    pesan = susun_pesan(hasil)
    assert len(pesan) <= MAX_TELEGRAM_CHARS
    assert "peringatan lain dipotong" in pesan
    assert "[kurung]" not in pesan


def test_weekly_schedule_gate_and_dedup(monkeypatch):
    sent_messages: list[str] = []

    async def fake_audit(_db):
        cek = [_sample_check("fee_positif", "ok", 0, "Fee positif", "Aman")]
        return {
            "diperiksa_at": "2026-11-03T10:00:00+07:00",
            "cek": cek,
            "ringkas": hitung_ringkas(cek),
        }

    async def fake_send(text: str, parse_mode: str = "Markdown") -> bool:
        sent_messages.append(text)
        return True

    monkeypatch.setattr(audit_mingguan, "_last_sent_week", None)
    monkeypatch.setattr(audit_mingguan, "jalankan_audit", fake_audit)
    monkeypatch.setattr(audit_mingguan, "send_telegram_message", fake_send)

    monday = datetime(2026, 11, 2, 10, 30, tzinfo=WIB)
    res_mon = asyncio.run(run_weekly_audit_if_due(None, now=monday))
    assert res_mon["sent"] is False
    assert sent_messages == []

    tue_early = datetime(2026, 11, 3, 9, 59, tzinfo=WIB)
    res_early = asyncio.run(run_weekly_audit_if_due(None, now=tue_early))
    assert res_early["sent"] is False
    assert sent_messages == []

    tue_ok = datetime(2026, 11, 3, 10, 5, tzinfo=WIB)
    res_ok = asyncio.run(run_weekly_audit_if_due(None, now=tue_ok))
    assert res_ok["sent"] is True
    assert len(sent_messages) == 1
    assert "semua ok" in sent_messages[0].lower()

    tue_later = datetime(2026, 11, 3, 14, 0, tzinfo=WIB)
    res_dup = asyncio.run(run_weekly_audit_if_due(None, now=tue_later))
    assert res_dup["sent"] is False
    assert len(sent_messages) == 1


def test_rincian_audit_rejects_unknown_key():
    import asyncio
    import pytest
    from services.audit_mingguan import rincian_audit

    with pytest.raises(ValueError):
        asyncio.run(rincian_audit(None, "'; DROP TABLE clean_sales; --"))


def test_metrik_gagal_menyebut_nama_tanpa_garis_bawah():
    from services.audit_mingguan import _metrik_gagal
    teks = _metrik_gagal([
        {"nama": "cancellation_rate", "nilai": 25, "target": {"value": 5, "comparator": "<"}, "lolos": False},
        {"nama": "shop_rating", "nilai": 4.8, "target": {"value": 4.5, "comparator": ">="}, "lolos": True},
        {"nama": "metrik_baru_x", "nilai": 1, "target": {"value": 0, "comparator": "<="}, "lolos": False},
    ])
    assert teks == "pembatalan 25 (target <5), metrik baru x 1 (target <=0)"


def test_listing_lama_tidak_jadi_peringatan(monkeypatch):
    import asyncio
    from services import audit_mingguan, listing_health

    async def bermasalah(_db, mp):
        return [{"produk_id": "1", "status": "FREEZE", "nama": "LUNA x JOOL | Blouse"},
                {"produk_id": "2", "status": "FAILED", "nama": "TOKO CONTOH Dahlia | Kaftan"}]
    monkeypatch.setattr(listing_health, "bermasalah", bermasalah)

    class _DB:
        async def execute(self, *_a, **_k):
            return type("R", (), {"all": lambda _s: [type("Row", (), {"product_id": "1", "status": "FREEZE"})()]})()

    baru, lama, nama = asyncio.run(audit_mingguan._listing_tiktok_bermasalah(_DB()))
    assert (baru, lama, nama) == (1, 1, "Dahlia")
