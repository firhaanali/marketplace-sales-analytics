"""
Runner migrasi (db/migrate.py) — aturan file yang dijalankan.

Nomor migrasi harus unik: dua sesi kerja (otomasi di PC + sesi cloud) bisa
sama-sama membuat 048_*.sql; runner akan menjalankan keduanya dalam urutan
nama yang belum tentu disengaja. Lebih baik ketahuan di test daripada di prod.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.migrate import BASELINE, _nomor, daftar_file  # noqa: E402


def test_nomor_migrasi_unik():
    ganda = [n for n, c in Counter(_nomor(p) for p in daftar_file()).items() if c > 1]
    assert not ganda, f"nomor migrasi ganda: {ganda}"


def test_file_rollback_tidak_ikut_dijalankan():
    assert not [p for p in daftar_file() if p.name.endswith(".down.sql")]


def test_urut_dan_berlanjut_dari_baseline():
    nomor = [_nomor(p) for p in daftar_file()]
    assert nomor == sorted(nomor)
    assert BASELINE in nomor and max(nomor) > BASELINE
