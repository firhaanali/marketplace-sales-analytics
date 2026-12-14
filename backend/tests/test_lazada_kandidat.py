import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

from api.report_profit import get_cakupan_marketplace


def run(tiktok, lazada):
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[MagicMock(all=lambda: tiktok), MagicMock(all=lambda: []), MagicMock(all=lambda: lazada)])
    return asyncio.run(get_cakupan_marketplace(db))


def row(sku, status, product_id, when=None):
    return (sku, sku.split('-')[0], 1, status, when or datetime.now(timezone.utc), product_id)


def test_missing_snapshot_does_not_claim_any_product_is_absent():
    result = run([row('Baju-Merah-M', 'ACTIVATE', '1')], [])
    assert result['lazada_kandidat']['data_tersedia'] is False
    assert result['lazada_kandidat']['items'] == []


def test_nonactive_unknown_and_ambiguous_sources_are_distinguished():
    tiktok = [row('Baju-Merah-M', 'ACTIVATE', '1'), row('Baju-Biru-M', 'ACTIVATE', '2'),
              row('Rok-Hitam-M', 'ACTIVATE', '3'), row('Rosella-Putih-M', 'ACTIVATE', '4')]
    lazada = [row('Baju-Merah-M', 'inactive', '10'), row('Rok-Hitam-M', 'MYSTERY', '11')]
    items = {item['kunci']: item for item in run(tiktok, lazada)['lazada_kandidat']['items']}
    assert items['baju']['indikasi'] == 'ada_tidak_aktif'
    assert items['baju']['sumber_ambigu'] is True
    assert items['baju']['sku_lazada'] == ['Baju-Merah-M']
    assert items['rok']['indikasi'] == 'status_tidak_dikenal'
    assert items['rosella']['indikasi'] == 'belum_tercocok'


def test_active_lazada_listing_is_not_a_candidate():
    tiktok = [row('Baju-Merah-M', 'ACTIVATE', '1')]
    lazada = [row('Baju-Merah-M', 'ACTIVE', '10')]
    assert run(tiktok, lazada)['lazada_kandidat']['items'] == []


def test_stale_timestamp_marked_and_candidates_not_truncated():
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    tiktok = [row(f'Produk{i}-Putih-M', 'ACTIVATE', str(i)) for i in range(90)]
    lazada = [row('Lain-Biru-M', 'active', '200', old)]
    result = run(tiktok, lazada)
    assert result['lazada_kandidat']['snapshot_lama'] == ['lazada']
    assert len(result['lazada_kandidat']['items']) == 90
    assert len(result['celah']) == 80
