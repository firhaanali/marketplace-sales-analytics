"""Runner migrasi SQL — mencatat yang sudah diterapkan di `schema_migrations`.

Sebelumnya setiap file di db/migrations/ dijalankan manual lewat psql, dan
tidak ada catatan mana yang sudah jalan. Akibatnya urutan "migrasi dulu,
baru deploy" bergantung pada ingatan — dan kode yang sudah merujuk kolom
baru (mis. users.akses) membuat login gagal total bila migrasinya terlewat.

Pemakaian (dari folder backend/):
    python -m db.migrate              # hanya MENAMPILKAN yang tertunda
    python -m db.migrate --terapkan   # menerapkan yang tertunda, berurutan

Atau set env MIGRASI_OTOMATIS=true di Railway: backend menerapkan migrasi
tertunda sendiri saat menyala, sebelum melayani request (lihat main.py).

Baseline: migrasi 001–044 diterapkan manual sebelum runner ini ada. Pada
database yang SUDAH berisi tabel tetapi belum punya `schema_migrations`,
nomor ≤ BASELINE dicatat sebagai sudah diterapkan tanpa dijalankan ulang.
Database kosong (lingkungan baru) menjalankan semuanya dari 001.

Setiap file dijalankan sebagai satu kiriman SQL (simple query protocol):
tanpa BEGIN/COMMIT eksplisit, Postgres menjalankannya dalam satu transaksi
implisit — gagal di tengah berarti tidak ada yang berubah. File `*.down.sql`
(rollback) tidak pernah dijalankan otomatis.
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine

FOLDER = Path(__file__).resolve().parent / "migrations"
BASELINE = 44

_POLA = re.compile(r"^(\d{3})_.+\.sql$")

_BUAT_TABEL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    nama          TEXT PRIMARY KEY,
    diterapkan_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    catatan       TEXT
)
"""


def daftar_file() -> list[Path]:
    hasil = [p for p in FOLDER.iterdir()
             if _POLA.match(p.name) and not p.name.endswith(".down.sql")]
    return sorted(hasil, key=lambda p: p.name)


def _nomor(p: Path) -> int:
    return int(_POLA.match(p.name).group(1))


async def _driver(conn):
    """Koneksi asyncpg mentah — perlu untuk SQL multi-pernyataan."""
    raw = await conn.get_raw_connection()
    return raw.driver_connection


async def _ada_tabel(apg, nama: str) -> bool:
    return bool(await apg.fetchval("SELECT to_regclass($1) IS NOT NULL", nama))


async def tertunda(engine: AsyncEngine) -> list[str]:
    """Nama migrasi yang belum diterapkan — HANYA MEMBACA.

    Bila tracker belum ada di database berisi data, baseline dianggap
    berlaku (≤ BASELINE sudah diterapkan) tanpa menulis apa pun.
    """
    async with engine.connect() as conn:
        apg = await _driver(conn)
        if await _ada_tabel(apg, "schema_migrations"):
            sudah = {r["nama"] for r in await apg.fetch("SELECT nama FROM schema_migrations")}
        elif await _ada_tabel(apg, "clean_sales"):
            sudah = {p.name for p in daftar_file() if _nomor(p) <= BASELINE}
        else:
            sudah = set()
    return [p.name for p in daftar_file() if p.name not in sudah]


async def terapkan(engine: AsyncEngine, log=print) -> list[str]:
    """Terapkan semua migrasi tertunda berurutan. Berhenti di kegagalan
    pertama (exception diteruskan) — migrasi sesudahnya bisa bergantung
    pada yang gagal."""
    diterapkan: list[str] = []
    async with engine.connect() as conn:
        apg = await _driver(conn)
        baru = not await _ada_tabel(apg, "schema_migrations")
        berisi = await _ada_tabel(apg, "clean_sales")
        await apg.execute(_BUAT_TABEL)
        if baru and berisi:
            if not await _ada_tabel(apg, "return_requests"):
                raise RuntimeError(
                    "Baseline dibatalkan: tabel return_requests (migrasi 044) tidak ada, "
                    "jadi tidak bisa dipastikan 001–044 sudah diterapkan. Jalankan "
                    "migrasi yang kurang secara manual dulu.")
            for p in daftar_file():
                if _nomor(p) <= BASELINE:
                    await apg.execute(
                        "INSERT INTO schema_migrations (nama, catatan) VALUES ($1, 'baseline') "
                        "ON CONFLICT DO NOTHING", p.name)
            log(f"Baseline: 001–{BASELINE:03d} dicatat sebagai sudah diterapkan.")

        sudah = {r["nama"] for r in await apg.fetch("SELECT nama FROM schema_migrations")}
        for p in daftar_file():
            if p.name in sudah:
                continue
            log(f"Menerapkan {p.name} …")
            await apg.execute(p.read_text(encoding="utf-8"))
            await apg.execute(
                "INSERT INTO schema_migrations (nama) VALUES ($1) ON CONFLICT DO NOTHING", p.name)
            diterapkan.append(p.name)
    return diterapkan


async def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--terapkan", action="store_true",
                    help="terapkan migrasi tertunda (tanpa ini hanya menampilkan)")
    args = ap.parse_args(argv)

    from config.database import engine
    try:
        if args.terapkan:
            hasil = await terapkan(engine)
            print(f"Selesai: {len(hasil)} migrasi diterapkan" + (f" ({', '.join(hasil)})" if hasil else ""))
        else:
            sisa = await tertunda(engine)
            if sisa:
                print("Tertunda:\n  " + "\n  ".join(sisa))
                print("Jalankan: python -m db.migrate --terapkan")
            else:
                print("Semua migrasi sudah diterapkan.")
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
