from api.report_pesanan import laba_tampil


def test_returned_order_never_shows_the_estimate():
    # the 13 Dec 2026 case: Lazada COD, failed delivery, settlement Rp0, estimate Rp42.057
    assert laba_tampil("retur", {"laba": 42057, "dasar": "estimasi", "settle": 0}) == {"laba": None, "laba_dasar": None}


def test_returned_order_shows_only_what_the_marketplace_kept():
    # goods come back, so HPP is not lost: the loss is the negative settlement alone
    assert laba_tampil("retur", {"laba": -95000, "dasar": "estimasi", "settle": -12500.4}) == {"laba": -12500, "laba_dasar": "retur"}


def test_other_orders_unchanged():
    info = {"laba": 60070, "dasar": "settlement", "settle": 160000}
    assert laba_tampil("selesai", info) == {"laba": 60070, "laba_dasar": "settlement"}
    assert laba_tampil("diproses", {"laba": 43920, "dasar": "estimasi", "settle": 0}) == {"laba": 43920, "laba_dasar": "estimasi"}
    assert laba_tampil("dibatalkan", info) == {"laba": None, "laba_dasar": None}
    assert laba_tampil("selesai", None) == {"laba": None, "laba_dasar": None}


def test_review_lists_put_the_most_recent_return_first():
    """13 Dec 2026, owner: recent cases can still be disputed; sorting by count kept year-old buyers on top."""
    from api.report_profit import _terbaru_dulu
    daftar = [{"p": "lama", "kasus": 4, "terakhir": "2026-04-12T10:00:00+00:00"},
              {"p": "baru", "kasus": 2, "terakhir": "2026-11-28T10:00:00+00:00"},
              {"p": "tanpa", "kasus": 3, "terakhir": None},
              {"p": "seri", "kasus": 2, "terakhir": "2026-11-28T10:00:00+00:00"}]
    assert [x["p"] for x in _terbaru_dulu(daftar)] == ["baru", "seri", "lama", "tanpa"]
