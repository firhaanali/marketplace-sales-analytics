"""Lazada promos can start at a scheduled time: a Flexi Combo overlapping a running one is refused (E023, 14 Dec 2026)."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from api.lazada_write import FlexiIn, _mulai, preview_flexi


def test_scheduled_start_within_bounds():
    nanti = datetime.now(timezone.utc) + timedelta(days=2)
    assert abs((_mulai(int(nanti.timestamp() * 1000)) - nanti).total_seconds()) < 0.01
    tanpa = _mulai(None) - datetime.now(timezone.utc)
    assert timedelta(minutes=9) < tanpa <= timedelta(minutes=10)


@pytest.mark.parametrize("geser", [timedelta(minutes=1), timedelta(days=15), timedelta(hours=-1)])
def test_scheduled_start_out_of_bounds(geser):
    with pytest.raises(HTTPException):
        _mulai(int((datetime.now(timezone.utc) + geser).timestamp() * 1000))


def test_flexi_preview_uses_scheduled_start():
    mulai = int((datetime.now(timezone.utc) + timedelta(days=2)).timestamp() * 1000)
    r = asyncio.run(preview_flexi(FlexiIn(shop_id="1", nama="Flexi Combo Des 2026", tingkat=[(2, 3), (3, 4)],
                                          kuota_pesanan=10, hari=30, mulai_ms=mulai)))
    assert r["params"]["start_time"] == str(mulai)
    assert r["params"]["end_time"] == str(mulai + 30 * 86400 * 1000)
    assert r["ready_to_execute"]
