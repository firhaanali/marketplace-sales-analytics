"""
Webhook pesanan TikTok/Shopee: tanda tangan HMAC dan penyaringan status.

Yang dikunci: tanda salah/kosong/kunci kosong → 401; hanya status pesanan baru yang
memicu pembacaan API (status pesanan lama seperti dikirim/selesai tidak).
"""
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from api import webhook_marketplace as wm  # noqa: E402
from config.settings import settings  # noqa: E402


def _hex(kunci: str, pesan: bytes) -> str:
    return hmac.new(kunci.encode(), pesan, hashlib.sha256).hexdigest()


@pytest.fixture
def klien(monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_APP_KEY", "kunci-app")
    monkeypatch.setattr(settings, "TIKTOK_APP_SECRET", "rahasia-app")
    monkeypatch.setattr(settings, "SHOPEE_PARTNER_KEY", "rahasia-partner")
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://contoh.test")
    dipanggil = []

    async def palsu(marketplace, shop_id, order_id):
        dipanggil.append((marketplace, shop_id, order_id))

    monkeypatch.setattr(wm, "_proses", palsu)
    app = FastAPI()
    app.include_router(wm.router_public)
    return TestClient(app), dipanggil


def _tiktok(c, isi: dict, tanda: str | None = None):
    body = json.dumps(isi).encode()
    tanda = tanda if tanda is not None else _hex("rahasia-app", b"kunci-app" + body)
    return c.post("/webhook/tiktok", content=body, headers={"Authorization": tanda})


def _shopee(c, isi: dict, tanda: str | None = None):
    body = json.dumps(isi).encode()
    tanda = tanda if tanda is not None else _hex(
        "rahasia-partner", b"https://contoh.test/webhook/shopee|" + body)
    return c.post("/webhook/shopee", content=body, headers={"Authorization": tanda})


def test_tiktok_pesanan_baru_diproses(klien):
    c, dipanggil = klien
    r = _tiktok(c, {"type": 1, "shop_id": "77", "data": {"order_id": "580", "order_status": "AWAITING_SHIPMENT"}})
    assert r.status_code == 200 and r.content == b""
    assert dipanggil == [("tiktok", "77", "580")]


@pytest.mark.parametrize("status", ["UNPAID", "IN_TRANSIT", "DELIVERED", "COMPLETED", "CANCELLED"])
def test_tiktok_status_lain_tidak_memanggil_api(klien, status):
    c, dipanggil = klien
    r = _tiktok(c, {"type": 1, "shop_id": "77", "data": {"order_id": "580", "order_status": status}})
    assert r.status_code == 200 and dipanggil == []


def test_tiktok_tipe_lain_diabaikan(klien):
    c, dipanggil = klien
    assert _tiktok(c, {"type": 5, "data": {"order_id": "580", "order_status": "AWAITING_SHIPMENT"}}).status_code == 200
    assert dipanggil == []


@pytest.mark.parametrize("tanda", ["", "abc", _hex("salah", b"kunci-app{}")])
def test_tiktok_tanda_salah_ditolak(klien, tanda):
    c, dipanggil = klien
    assert _tiktok(c, {"type": 1}, tanda=tanda).status_code == 401
    assert dipanggil == []


def test_tiktok_rahasia_kosong_selalu_ditolak(klien, monkeypatch):
    c, _ = klien
    monkeypatch.setattr(settings, "TIKTOK_APP_SECRET", "")
    body = b"{}"
    assert c.post("/webhook/tiktok", content=body,
                  headers={"Authorization": _hex("", b"kunci-app" + body)}).status_code == 401


def test_shopee_pesanan_baru_diproses(klien):
    c, dipanggil = klien
    r = _shopee(c, {"code": 3, "shop_id": 123, "data": {"ordersn": "2611ABC", "status": "READY_TO_SHIP"}})
    assert r.status_code == 200 and r.content == b""
    assert dipanggil == [("shopee", "123", "2611ABC")]


@pytest.mark.parametrize("status", ["UNPAID", "PROCESSED", "SHIPPED", "COMPLETED", "CANCELLED"])
def test_shopee_status_lain_tidak_memanggil_api(klien, status):
    c, dipanggil = klien
    _shopee(c, {"code": 3, "shop_id": 123, "data": {"ordersn": "2611ABC", "status": status}})
    assert dipanggil == []


def test_shopee_tanda_atas_url_lain_ditolak(klien):
    c, dipanggil = klien
    body = json.dumps({"code": 3}).encode()
    tanda = _hex("rahasia-partner", b"https://penyerang.test/webhook/shopee|" + body)
    assert c.post("/webhook/shopee", content=body, headers={"Authorization": tanda}).status_code == 401
    assert dipanggil == []


def test_shopee_tanda_atas_host_publik_diterima(klien):
    """Di balik proxy: URL terdaftar = https://<host>/webhook/shopee."""
    c, _ = klien
    body = b'{"code": 0}'
    tanda = _hex("rahasia-partner", b"https://testserver/webhook/shopee|" + body)
    assert c.post("/webhook/shopee", content=body, headers={"Authorization": tanda}).status_code == 200


def test_shopee_kunci_push_terpisah(klien, monkeypatch):
    c, dipanggil = klien
    monkeypatch.setattr(settings, "SHOPEE_PUSH_PARTNER_KEY", "kunci-push")
    body = json.dumps({"code": 3, "shop_id": 1, "data": {"ordersn": "X1", "status": "READY_TO_SHIP"}}).encode()
    tanda = _hex("kunci-push", b"https://contoh.test/webhook/shopee|" + body)
    assert c.post("/webhook/shopee", content=body, headers={"Authorization": tanda}).status_code == 200
    assert dipanggil == [("shopee", "1", "X1")]


def test_diagnosa_tiktok_membedakan_penyebab_penolakan(monkeypatch):
    monkeypatch.setattr(settings, "TIKTOK_APP_KEY", "kunci-app")
    monkeypatch.setattr(settings, "TIKTOK_APP_SECRET", "rahasia-app")
    body = b'{"type":1}'
    benar = wm.diagnosa_tiktok(body, _hex("rahasia-app", b"kunci-app" + body))
    assert benar["cocok_key_plus_body"] and not benar["cocok_body_saja"]
    varian = wm.diagnosa_tiktok(body, _hex("rahasia-app", body))
    assert varian["cocok_body_saja"] and not varian["cocok_key_plus_body"]
    app_lain = wm.diagnosa_tiktok(body, _hex("rahasia-lain", b"kunci-app" + body))
    assert not app_lain["cocok_body_saja"] and not app_lain["cocok_key_plus_body"]
    assert "rahasia" not in str(app_lain)


def test_lazada_push_pesanan_memicu_putaran(klien, monkeypatch):
    c, _ = klien
    monkeypatch.setattr(settings, "LAZADA_APP_KEY", "kunci-lz")
    monkeypatch.setattr(settings, "LAZADA_APP_SECRET", "rahasia-lz")
    diminta = []
    monkeypatch.setattr(wm.siklus_stok, "minta", lambda pesanan_baru=True: diminta.append(pesanan_baru) or True)
    body = json.dumps({"message_type": 0, "data": {"trade_order_id": "1", "order_status": "pending"}}).encode()
    ok = c.post("/webhook/lazada", content=body, headers={"Authorization": _hex("rahasia-lz", b"kunci-lz" + body)})
    assert ok.status_code == 200 and diminta == [True]
    salah = c.post("/webhook/lazada", content=body, headers={"Authorization": "00"})
    assert salah.status_code == 401
    assert wm.pesanan_masuk.STATUS["webhook"]["lazada"]["jumlah_ditolak"] >= 1
