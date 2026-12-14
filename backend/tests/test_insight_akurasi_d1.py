import asyncio
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import sqlite

from api import report_insight, report_promo


class Captured(Exception):
    pass


class CaptureDB:
    def __init__(self, target):
        self.target, self.calls, self.query = target, 0, None

    async def execute(self, query, *args, **kwargs):
        self.calls += 1
        if self.calls == self.target:
            self.query = query
            raise Captured
        result = SimpleNamespace(
            one=lambda: SimpleNamespace(net_sales=0, hpp=0, laba_sku=0, orders=0, sku_count=0, n=0, fees=0, loss=0),
            all=lambda: [], scalar_one=lambda: 0,
        )
        return result


@pytest.mark.parametrize('kind', ['promo', 'marketplace'])
def test_margin_tergabung_tertimbang_dua_bulan(kind):
    db = CaptureDB(1 if kind == 'promo' else 6)
    with pytest.raises(Captured):
        if kind == 'promo':
            asyncio.run(report_promo._get_promo_recommendations_impl('tiktok', 3, 5, False, 30, db))
        else:
            asyncio.run(report_insight.get_marketplace_recommendations('tiktok', 3, db))
    sql = str(db.query.compile(dialect=sqlite.dialect(), compile_kwargs={'literal_binds': True}))
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE sales_profit_fact (seller_sku TEXT, marketplace TEXT, nama_produk TEXT, bulan TEXT, qty INTEGER, net_sales REAL, laba_bersih REAL, hpp_per_unit REAL, margin_pct REAL)')
    now = datetime.now(timezone.utc)
    current = f'{now.year:04d}-{now.month:02d}'
    prev = f'{now.year - (now.month == 1):04d}-{(now.month - 2) % 12 + 1:02d}'
    conn.executemany('INSERT INTO sales_profit_fact VALUES (?,?,?,?,?,?,?,?,?)', [
        ('A', 'tiktok', 'A', current, 1, 100, 80, 10, 80),
        ('A', 'tiktok', 'A', prev, 9, 900, 90, 10, 10),
    ])
    cursor = conn.execute(sql)
    row = dict(zip([d[0] for d in cursor.description], cursor.fetchone()))
    assert row['avg_margin_pct' if kind == 'promo' else 'margin_pct'] == pytest.approx(17)


def test_below_breakeven_does_not_raise_prices_without_90_day_sales(monkeypatch):
    from unittest.mock import AsyncMock
    from services import opportunity_engine, stok_efektif, stock_sync, settlement_ratio, harga_efektif
    monkeypatch.setattr(stok_efektif, 'kecepatan', AsyncMock(return_value={'sold-merah-m': 1}))
    monkeypatch.setattr(stock_sync, '_peta_alias', AsyncMock(return_value={('shopee', 'old-red'): 'sold-merah-m'}))
    monkeypatch.setattr(settlement_ratio, 'bulan_terakhir', AsyncMock(return_value=[]))
    monkeypatch.setattr(settlement_ratio, 'rasio_settlement', AsyncMock(return_value=[]))
    monkeypatch.setattr(harga_efektif, 'harga_efektif_map', AsyncMock(return_value={}))
    rows = [SimpleNamespace(seller_sku='old-red', nama='Sold', stok=5, harga=100, hpp=100),
            SimpleNamespace(seller_sku='dead-red', nama='Dead', stok=5, harga=100, hpp=100)]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[SimpleNamespace(all=lambda: rows), SimpleNamespace(all=lambda: [])]), rollback=AsyncMock())
    result = {x['product_name']: x for x in asyncio.run(opportunity_engine._below_breakeven_rules(db))}
    assert 'Naikkan harga' in result['Sold']['action']
    assert 'cairkan' in result['Dead']['action'] and 'Naikkan harga' not in result['Dead']['action']


def test_periode_setara_clips_short_month_and_preserves_time():
    from datetime import timedelta
    wib = timezone(timedelta(hours=7))
    current_start, current_end, previous_start, previous_end = report_insight._periode_setara(datetime(2026, 3, 31, 12, 30, tzinfo=wib))
    assert (current_start.day, current_end.day, previous_start.day, previous_end.day) == (1, 28, 1, 28)
    assert current_end.hour == previous_end.hour == 12
    assert current_end - current_start == previous_end - previous_start


def test_promo_proposals_use_equal_period_quantities_and_do_not_promise_no_loss():
    from unittest.mock import AsyncMock
    current = SimpleNamespace(seller_sku='A', marketplace='tiktok', nama_produk='A', qty=2, net_sales=200,
                              laba_bersih=60, margin_pct=30, hpp_per_unit=50)
    periods = SimpleNamespace(seller_sku='A', prev_qty=10, curr_qty=1)
    sku = SimpleNamespace(seller_sku='A', tiktok_sku_id='1')
    stock = SimpleNamespace(tiktok_sku_id='1', stock_available=40, fetched_at=None)
    batches = [[current], [periods], [], [sku], [stock], [], [], [], [], [], []]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[SimpleNamespace(all=lambda b=b: b) for b in batches]))
    result = asyncio.run(report_insight.get_action_proposals(db))
    stagnant = next(p for p in result['proposals'] if p['id'] == 'sales_stagnant_promo')
    clearance = next(p for p in result['proposals'] if p['id'] == 'high_stock_slow_movement')
    assert stagnant['preview_table'][0]['curr_qty'] == 1
    assert stagnant['preview_table'][0]['prev_qty'] == 10
    assert 'tanpa rugi' not in clearance['rationale']
    assert 'titik impas' in clearance['rationale']


def test_promo_reason_does_not_guarantee_loss_free_discount():
    reason = report_promo._suggest_reason('diskon', 20, 5, 15)
    assert 'tanpa merugi' not in reason
    assert 'titik impas' in reason


def test_unknown_stock_is_not_reported_as_zero_or_restock():
    from services.opportunity_engine import _sales_drop_stock_message
    cause, action = _sales_drop_stock_message(None)
    assert 'belum diketahui' in cause
    assert 'restock' not in action.lower() and 'menipis' not in cause
    assert 'restock' in _sales_drop_stock_message(0)[1].lower()
    assert 'masih ada' in _sales_drop_stock_message(20)[0]


def test_retur_baseline_zero_and_two_month_average():
    assert report_insight._retur_spike(150_000, 0, 2)['title'] == 'Retur naik dari rata-rata nol'
    assert report_insight._retur_spike(150_000, 100_000, 2) is None
    assert '2 bulan' in report_insight._retur_spike(300_000, 100_000, 2)['subtitle']
    class ReturnDB:
        query = None
        async def execute(self, query):
            if 'return_losses' in str(query) and ' IN ' in str(query):
                self.query = query
                raise Captured
            result = SimpleNamespace()
            result.scalars = lambda: result
            result.all = lambda: []
            result.scalar = lambda: 0
            return result
    db = ReturnDB()
    with pytest.raises(Captured):
        asyncio.run(report_insight.get_action_items(db))
    sql = str(db.query.compile(dialect=sqlite.dialect(), compile_kwargs={'literal_binds': True}))
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE return_losses (bulan TEXT, kerugian_total REAL)')
    now = datetime.now(timezone.utc)
    for offset, value in [(1, 100_000), (2, 300_000)]:
        month = (now.month - offset - 1) % 12 + 1
        year = now.year + (now.month - offset - 1) // 12
        conn.execute('INSERT INTO return_losses VALUES (?,?)', (f'{year:04d}-{month:02d}', value))
    assert conn.execute(sql).fetchone()[0] == 200_000


def test_weekly_audit_missing_shop_health_is_warning(monkeypatch):
    from unittest.mock import AsyncMock
    from services import audit_mingguan
    monkeypatch.setattr(audit_mingguan, '_scalar_int', AsyncMock(return_value=0))
    monkeypatch.setattr(audit_mingguan.stok_gudang, 'muat_produk', AsyncMock(return_value={'ringkasan': {}}))
    monkeypatch.setattr(audit_mingguan.shop_health, 'ringkas', AsyncMock(return_value={'shopee': None}))
    monkeypatch.setattr(audit_mingguan, '_listing_tiktok_bermasalah', AsyncMock(return_value=(0, 0, '')))
    result = asyncio.run(audit_mingguan.jalankan_audit(SimpleNamespace()))
    check = next(c for c in result['cek'] if c['kunci'] == 'kesehatan_toko_shopee')
    assert check['status'] == 'peringatan' and check['nilai'] is None


def test_briefing_limits_fallback_and_does_not_sum_loss_exposure(monkeypatch):
    from unittest.mock import AsyncMock
    from services import opportunity_engine, opportunity_ai, telegram_notify
    data = {'opportunities': [{'type': 'below_breakeven', 'title': f'Produk {i}', 'action': 'Tinjau', 'potensi_omzet_bulan': 10_000} for i in range(5)],
            'total': 5, 'by_severity': {'high': 0, 'medium': 5}, 'potensi_total_bulan': 0}
    monkeypatch.setattr(opportunity_engine, 'compute_opportunities', AsyncMock(return_value=data))
    monkeypatch.setattr(opportunity_ai, 'generate_briefing', AsyncMock(return_value=None))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(telegram_notify, 'send_telegram_message', send)
    asyncio.run(opportunity_engine.run_opportunity_briefing(None, force=True, top_n=2))
    text = send.await_args.args[0]
    assert 'Produk 0' in text and 'Produk 1' in text and 'Produk 2' not in text
    assert '10.000/bln' not in text
    assert 'below_breakeven' not in opportunity_engine._OMZET_BULANAN


def test_no_forecast_when_all_selected_models_fail(monkeypatch):
    from datetime import date
    import numpy as np
    import pandas as pd
    from services import prediksi
    today = date(2026, 11, 16)
    def model(train, target):
        if target[0].year == today.year and target[0].month == today.month:
            raise RuntimeError('forecast unavailable')
        return np.ones(len(target))
    monkeypatch.setattr(prediksi, '_daftar_model', lambda _: {'test': model})
    series = pd.Series(1.0, index=pd.date_range('2024-01-01', '2026-11-15'))
    result = prediksi.ramal(series, today)
    assert result['cukup_data'] is False and result['forecast'] is None
    assert 'gagal' in result['message']


def test_active_promo_resolves_manual_synced_sku_and_product_ids():
    from unittest.mock import AsyncMock
    promo = SimpleNamespace(id=1, nama='Flash', marketplace='tiktok', synced_products=[
        {'tiktok_product_id': 'product-1', 'skus': [{'tiktok_sku_id': 'sku-1'}]},
        {'tiktok_product_id': 'product-2', 'skus': []},
    ])
    manual = SimpleNamespace(promotion_id=1, seller_sku='Manual')
    sku_row = SimpleNamespace(tiktok_sku_id='sku-1', tiktok_product_id='product-1', seller_sku='Synced')
    product_row = SimpleNamespace(tiktok_sku_id='sku-2', tiktok_product_id='product-2', seller_sku='Product')
    batches = [[promo], [manual], [sku_row], [product_row]]
    db = SimpleNamespace(execute=AsyncMock(side_effect=[SimpleNamespace(all=lambda b=b: b) for b in batches]))
    result = asyncio.run(report_promo._active_promo_skus(db, datetime.now(timezone.utc), 'tiktok'))
    assert result == {('Manual', 'tiktok'): 'Flash', ('Synced', 'tiktok'): 'Flash', ('Product', 'tiktok'): 'Flash'}
