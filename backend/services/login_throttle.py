"""Pembatas percobaan login (in-memory, sliding window).

Aman selama Railway 1 replika (sama seperti scheduler).

- Percobaan DICATAT saat dicek (`mulai_percobaan`, sebelum await apa pun) lalu
  dibatalkan bila login berhasil — jadi request paralel tidak bisa lolos
  bersamaan di bawah batas (TOCTOU).
- Batas keras per (username, IP) dan per IP. Batas per username saja (tanpa IP)
  sengaja jauh lebih longgar: penyerang yang memalsukan IP tetap tertahan, tapi
  tidak bisa mengunci akun pemilik hanya dengan 10 tebakan.
- Kunci IP dikelompokkan per /64 untuk IPv6 (satu pengguna menguasai 2^64 alamat).
- Tabel per kelas: kunci IP (`i:`) dan kunci akun (`p:`/`u:`) punya batas sendiri. Bila kelas akun penuh,
  percobaan TETAP diproses dengan batas IP saja (tanpa membuat kunci akun baru) dan dicatat di log —
  tidak ada fail-closed global, tidak ada counter aktif yang dibuang.
- IP dibaca dari entri PALING KANAN X-Forwarded-For (ditambahkan proxy Railway);
  entri kiri bisa dipalsukan klien.
"""
import ipaddress
import logging
import time
from collections import deque

from fastapi import Request

logger = logging.getLogger(__name__)

WINDOW_S = 15 * 60
MAX_PER_PAIR = 10
MAX_PER_IP = 30
MAX_PER_USERNAME = 100
MAX_KEYS_IP = 50_000
MAX_KEYS_AKUN = 20_000
MAX_USERNAME_LEN = 64

_gagal: dict[str, deque] = {}


def _normalisasi(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip[:64]
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped  # ::ffff:a.b.c.d semuanya ada di ::/64 — kelompokkan sebagai IPv4-nya
    if addr.version == 6:
        return str(ipaddress.ip_network(f"{addr}/64", strict=False).network_address) + "/64"
    return str(addr)


def ip_klien(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return _normalisasi(forwarded.split(",")[-1].strip())
    return _normalisasi(request.client.host) if request.client else "unknown"


def _kunci(username: str, ip: str) -> list[tuple[str, int]]:
    u = username.lower()[:MAX_USERNAME_LEN]
    return [(f"p:{u}|{ip}", MAX_PER_PAIR), (f"i:{ip}", MAX_PER_IP), (f"u:{u}", MAX_PER_USERNAME)]


def _segarkan(key: str, now: float) -> deque:
    q = _gagal.get(key)
    if q is None:
        return deque()
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if not q:
        _hapus(key)
        return deque()
    return q


_jumlah = {"i": 0, "akun": 0}


def _kelas(key: str) -> str:
    return "i" if key.startswith("i:") else "akun"


def _hapus(key: str) -> None:
    if _gagal.pop(key, None) is not None:
        _jumlah[_kelas(key)] -= 1


def _batas(kelas: str) -> int:
    return MAX_KEYS_IP if kelas == "i" else MAX_KEYS_AKUN


def _pangkas_kedaluwarsa(kelas: str, now: float) -> None:
    for key in [k for k in _gagal if _kelas(k) == kelas]:
        _segarkan(key, now)


def mulai_percobaan(username: str, ip: str, now: float | None = None) -> int:
    """Atomik (tanpa await): 0 = boleh dan percobaan dicatat; >0 = ditolak, sisa detik."""
    now = time.monotonic() if now is None else now
    kunci = _kunci(username, ip)
    tunggu = 0
    for key, batas in kunci:
        q = _segarkan(key, now)
        if len(q) >= batas:
            tunggu = max(tunggu, int(WINDOW_S - (now - q[0])) + 1)
    if tunggu:
        return tunggu
    for key, _ in kunci:
        if key not in _gagal:
            kelas = _kelas(key)
            if _jumlah[kelas] >= _batas(kelas):
                _pangkas_kedaluwarsa(kelas, now)
            if _jumlah[kelas] >= _batas(kelas):
                logger.warning("login_throttle: tabel %s penuh, kunci baru dilewati", kelas)
                continue
            _gagal[key] = deque()
            _jumlah[kelas] += 1
        _gagal[key].append(now)
    return 0


def login_berhasil(username: str, ip: str) -> None:
    """Hapus hitungan pasangan (username, IP) dan username; hitungan IP dibiarkan."""
    u = username.lower()[:MAX_USERNAME_LEN]
    _hapus(f"p:{u}|{ip}")
    _hapus(f"u:{u}")
    q = _gagal.get(f"i:{ip}")
    if q:
        q.pop()
        if not q:
            _hapus(f"i:{ip}")
