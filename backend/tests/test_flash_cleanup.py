"""R5: pembersih flash TikTok tidak mematikan promo yang sedang berjalan kecuali diminta."""
import asyncio
from types import SimpleNamespace

from services import tiktok_flash


class _Client:
    def __init__(self, promos):
        self.promos, self.dimatikan = promos, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def iter_promotions(self):
        for p in self.promos:
            yield p

    async def _post(self, path, payload):
        self.dimatikan.extend(payload["activity_ids"])


def _jalankan(monkeypatch, **kw):
    promos = [SimpleNamespace(title="Flash Sale 16/11", external_id="1", status="ONGOING", promotion_type="FLASHSALE"),
              SimpleNamespace(title="Flash Sale 17/11", external_id="2", status="NOT_START", promotion_type="FLASHSALE"),
              SimpleNamespace(title="Seller flash sale", external_id="3", status="NOT_START", promotion_type="FLASHSALE")]
    client = _Client(promos)

    async def from_db(db, shop_id):
        return client

    import services.tiktok_client as tc
    monkeypatch.setattr(tc.TikTokClient, "from_db", staticmethod(from_db))
    hasil = asyncio.run(tiktok_flash.deactivate_activities(None, "s", r"^Flash Sale \d\d/\d\d", **kw))
    return client.dimatikan, hasil


def test_bawaan_tidak_mematikan_yang_berjalan(monkeypatch):
    mati, hasil = _jalankan(monkeypatch)
    assert mati == ["2"]
    assert any("ONGOING" in d for d in hasil["dilewati_beda_tipe"])


def test_termasuk_berjalan_eksplisit(monkeypatch):
    mati, _ = _jalankan(monkeypatch, termasuk_berjalan=True)
    assert mati == ["1", "2"]
