"""
Panduan ukuran: diambil dari deskripsi produk, digambar jadi PNG.

Lazada mewajibkan panduan ukuran dan hanya menerima **template id atau URL
gambar** — teks biasa ditolak (`BIZ_PRODUCT_SIZE_CHART_NOT_LEGAL`). Template
id milik TikTok tidak berlaku di sana, dan id yang dibalas Lazada saat
MEMBACA produk lama ternyata bukan id yang diterima saat MEMBUAT.

Yang tersisa adalah gambar. Ukurannya sendiri sudah ada — tertulis di
deskripsi produk ("Detail Ukuran: Lingkar Dada: 120 cm | ..."), jadi tidak
perlu ditanyakan maupun dikarang: dibaca dari sumber yang sama dengan yang
dilihat pembeli di TikTok, sehingga tidak mungkin bertentangan dengannya.
"""
from __future__ import annotations

import html
import io
import re

from config.logging_config import get_logger

logger = get_logger(__name__)

# Angka berukuran cm yang didahului label, mis. "Lingkar Dada: 120 cm".
# Titik dua OPSIONAL: sebagian deskripsi menulis "Lingkar Dada 120 cm" tanpa
# pemisah, dan mewajibkan titik dua membuat produk yang ukurannya lengkap
# tetap dianggap tidak punya ukuran. Kelas karakter label tidak memuat ':'
# sehingga label tetap berhenti di pemisah terdekat dan tidak menyerap
# awalan seperti "All Size:".
_POLA_UKUR = re.compile(
    r"([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s/]{2,28}?)\s*(?:\([A-Za-z]{1,4}\))?\s*[:：]?\s*(\d{1,3}(?:[.,]\d)?)\s*cm",
    re.I,
)
# Penanda awal bagian ukuran. Tanpa ini, angka "cm" dari bagian lain
# (toleransi ±1-3 cm, saran perawatan) ikut terbaca sebagai ukuran produk.
_AWAL_BAGIAN = re.compile(r"(detail\s*ukuran|ukuran\s*produk|size\s*detail)", re.I)
_AKHIR_BAGIAN = re.compile(r"(material|bahan\s*:|pilihan\s*warna|saran\s*perawatan|catatan)", re.I)


def teks_polos(deskripsi: str) -> str:
    t = re.sub(r"<[^>]+>", " ", deskripsi or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def baca_ukuran(deskripsi: str) -> list[tuple[str, str]]:
    teks = teks_polos(deskripsi)
    awal = _AWAL_BAGIAN.search(teks)
    if awal:
        potong = teks[awal.end():]
        habis = _AKHIR_BAGIAN.search(potong)
        if habis:
            potong = potong[:habis.start()]
    else:
        # Tanpa penanda bagian, seluruh teks dipakai — tapi itu berisiko
        # menyerap angka yang bukan ukuran, jadi hasilnya dibatasi.
        potong = teks

    hasil: list[tuple[str, str]] = []
    terlihat = set()
    for label, nilai in _POLA_UKUR.findall(potong):
        bersih = re.sub(r"\s+", " ", label).strip(" -|•·").strip()
        # Label kerap menempel pada kalimat sebelumnya ("cmCelana: Lingkar
        # Pinggang"); ambil beberapa kata terakhir saja.
        bersih = " ".join(bersih.split()[-4:])
        if not bersih or bersih.lower() in terlihat:
            continue
        terlihat.add(bersih.lower())
        hasil.append((bersih, f"{nilai} cm"))
        if len(hasil) >= 12:
            break
    return hasil


def gambar_png(judul: str, baris: list[tuple[str, str]]) -> bytes:
    from PIL import Image, ImageDraw

    # Lazada menolak gambar di bawah ukuran minimum
    # (`BIZ_PRODUCT_SIZE_CHART_IMAGE_INVALID`). Tabel ukuran yang pendek
    # menghasilkan gambar rendah, jadi tingginya dipaksa naik — ruang kosong
    # di bawah tabel tidak mengganggu, gambar yang ditolak mengganggu.
    MIN_SISI = 800
    lebar, tinggi_baris, pad = 900, 56, 40
    tinggi = max(MIN_SISI, pad * 2 + 90 + tinggi_baris * max(len(baris), 1))
    img = Image.new("RGB", (lebar, tinggi), "white")
    d = ImageDraw.Draw(img)

    d.text((pad, pad), (judul or "Panduan Ukuran")[:64], fill="black")
    d.text((pad, pad + 28), "Detail Ukuran", fill="#555")
    y = pad + 72
    d.line([(pad, y), (lebar - pad, y)], fill="#ccc", width=2)

    for i, (label, nilai) in enumerate(baris or [("Ukuran", "All Size")]):
        yy = y + 14 + i * tinggi_baris
        d.text((pad + 4, yy), label[:46], fill="#222")
        d.text((lebar - pad - 160, yy), nilai, fill="#222")
        d.line([(pad, yy + tinggi_baris - 14), (lebar - pad, yy + tinggi_baris - 14)],
               fill="#eee", width=1)

    d.text((pad, min(tinggi - pad, y + 24 + tinggi_baris * max(len(baris), 1))),
           "Toleransi pengukuran manual +/- 1-3 cm", fill="#888")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
