from types import SimpleNamespace

from services import izin


def _user(role="staff", **setel):
    return SimpleNamespace(role=role, izin=setel)


def test_switch_narrows_reads_and_writes():
    u = _user(laba="baca", marketplace="tidak")
    assert izin.boleh(u, "/report/profit/summary", "GET")
    assert not izin.boleh(u, "/report/profit/summary", "POST")
    assert not izin.boleh(u, "/api/shopee/write/harga", "GET")
    assert izin.boleh(u, "/report/stok-gudang/produk", "POST")      # no switch = the role decides


def test_superadmin_and_own_account_are_never_switched_off():
    assert izin.boleh(_user("superadmin", sistem="tidak"), "/users", "GET")
    assert izin.boleh(_user(laba="tidak", sistem="tidak"), "/auth/me", "GET")
    assert izin.boleh(_user(sistem="tidak"), "/push/langganan", "POST")
    assert izin.boleh(_user(harga_promo="baca"), "/report/campaign-isi-template", "POST")   # file in, file out


def test_rapikan_drops_unknown_groups_and_full_access():
    assert izin.rapikan({"laba": "baca", "x": "tidak", "stok": "ubah", "iklan": "rusak"}) == {"laba": "baca"}


def test_groups_pick_the_specific_prefix():
    assert izin.grup_path("/api/lazada/oauth/status") == "sistem"
    assert izin.grup_path("/api/lazada/inventory/sync") == "stok"
    assert izin.grup_path("/api/lazada/probe-iklan") == "marketplace"
    assert izin.grup_path("/report/profit-forecast") == "laba"
    assert izin.grup_path("/report/promo-effectiveness") == "harga_promo"


def test_every_guarded_endpoint_belongs_to_a_group():
    import main
    from deps.auth import get_current_user
    lepas = []
    for path, methods, calls in izin._rute(main.app.routes):
        dijaga = any(hasattr(c, "peran") or c is get_current_user for c in calls)
        if dijaga and izin.grup_path(path) is None and not any(izin._cocok(path, a) for a in izin._SELALU):
            lepas.append(path)
    assert lepas == []


def test_matrix_reads_the_role_guards():
    import main
    m = {g["kode"]: g for g in izin.matriks(main.app)["grup"]}
    assert all(g["endpoint"] > 0 for g in m.values())
    assert all(g["peran"]["superadmin"] != "tidak" for g in m.values())
    assert m["marketplace"]["peran"]["viewer"] == "tidak"
    # A viewer only reads: no group may let a viewer change anything.
    assert all(g["peran"]["viewer"] != "ubah" for g in m.values()), m


def test_every_group_says_what_it_opens_and_changes():
    import main
    assert set(izin.KETERANGAN) == set(izin.LABEL)
    for g in izin.matriks(main.app)["grup"]:
        assert g["lihat"]
        bisa_ubah = "ubah" in g["peran"].values()
        # reports-only groups carry no 'ubah' text, so the page never promises a change nobody can make
        assert bool(g["ubah"]) == bisa_ubah, g["kode"]
        assert "--" not in g["lihat"] + (g["ubah"] or "") and "—" not in g["lihat"] + (g["ubah"] or "")
