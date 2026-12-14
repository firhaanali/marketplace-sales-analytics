from services import tiktok_atur_kirim as t

SKRG = 1_792_900_000


def test_sidik_terikat_paket_status_metode():
    a = t.sidik("P1", "TO_FULFILL")
    assert a == t.sidik("P1", "TO_FULFILL")
    assert a != t.sidik("P2", "TO_FULFILL")
    assert a != t.sidik("P1", "AWAITING_COLLECTION")
    assert a != t.sidik("P1", "TO_FULFILL", "DROP_OFF")


def test_hanya_to_fulfill_boleh():
    assert t.evaluasi("TO_FULFILL", SKRG + 86400, SKRG)["dapat_diatur"] is True
    r = t.evaluasi("IN_TRANSIT", SKRG + 86400, SKRG)
    assert r["dapat_diatur"] is False and "IN_TRANSIT" in r["alasan_tolak"]


def test_preorder_dugaan_bila_batas_kirim_jauh():
    assert t.evaluasi("TO_FULFILL", SKRG + 3 * 86400, SKRG)["preorder_dugaan"] is False
    assert t.evaluasi("TO_FULFILL", SKRG + 20 * 86400, SKRG)["preorder_dugaan"] is True
    assert t.evaluasi("TO_FULFILL", None, SKRG)["preorder_dugaan"] is False
