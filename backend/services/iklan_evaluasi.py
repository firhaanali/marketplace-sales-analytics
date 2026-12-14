"""Evaluasi iklan: untung/rugi per kampanye dan rencana nyala/mati sesuai budget.

Murni (tanpa DB/API) supaya aturan uangnya bisa diuji. Satu definisi untuk
semua marketplace:
    margin kontribusi/unit = harga × (1 − biaya marketplace) − HPP
    ROAS impas             = harga ÷ margin kontribusi

ROAS di bawah impas berarti tiap rupiah iklan menghabiskan lebih dari laba
yang dibawanya. Biaya marketplace = `shopee_promo.fee_rate` — angka yang sama
dengan titik impas harga, supaya "rugi" berarti hal yang sama di semua fitur.
"""
from __future__ import annotations

# Belanja di bawah ini belum cukup untuk menilai — keputusan dari 2–3 klik
# hanya menebak.
MIN_BIAYA_DINILAI = 30_000
# Di atas impas tapi tipis: belum layak ditambah budget.
BATAS_UNTUNG = 1.2
# Produk dengan ROAS impas di atas ini tidak layak diiklankan sama sekali —
# iklan produk jarang menembusnya secara konsisten.
ROAS_IMPAS_MAKS = 6.0
MIN_STOK_IKLAN = 10


def roas_impas(harga: float | None, hpp: float | None, fee: float) -> float | None:
    """None = tidak bisa dinilai (data kosong) ATAU produk rugi tanpa iklan."""
    if not harga or not hpp or harga <= 0:
        return None
    margin = harga * (1 - fee) - hpp
    return harga / margin if margin > 0 else None


def nilai_kampanye(biaya: float, gmv: float, order: int, impas: float | None,
                   margin_unit: float | None = None) -> dict:
    """penilaian: belum_cukup_data | tidak_layak | rugi | impas | untung."""
    roas = gmv / biaya if biaya > 0 else None
    laba_iklan = (gmv / impas - biaya) if (impas and biaya > 0) else None
    if impas is None:
        penilaian, alasan = "tidak_layak", "HPP/harga kosong atau produk rugi tanpa iklan"
    elif biaya < MIN_BIAYA_DINILAI:
        # Pengecualian: sudah menghabiskan margin satu unit tanpa satu pun pesanan.
        if order == 0 and margin_unit and biaya >= margin_unit:
            penilaian, alasan = "rugi", "belanja sudah melebihi margin satu unit tanpa pesanan"
        else:
            penilaian, alasan = "belum_cukup_data", f"belanja < Rp{MIN_BIAYA_DINILAI:,}".replace(",", ".")
    elif roas < impas:
        penilaian, alasan = "rugi", f"ROAS {roas:.1f} di bawah impas {impas:.1f}"
    elif roas < impas * BATAS_UNTUNG:
        penilaian, alasan = "impas", f"ROAS {roas:.1f} tipis di atas impas {impas:.1f}"
    else:
        penilaian, alasan = "untung", f"ROAS {roas:.1f} di atas impas {impas:.1f}"
    return {"roas": round(roas, 2) if roas is not None else None,
            "roas_impas": round(impas, 2) if impas else None,
            "laba_setelah_iklan": round(laba_iklan) if laba_iklan is not None else None,
            "penilaian": penilaian, "alasan": alasan}


def susun_rencana(kampanye: list[dict], kandidat: list[dict], budget_harian: float,
                  budget_per_kampanye: float = 20_000) -> dict:
    aksi, terpakai = [], 0.0
    for k in sorted(kampanye, key=lambda x: -(x.get("laba_setelah_iklan") or 0)):
        if not k.get("berjalan"):
            continue
        p = k["penilaian"]
        habis = (k.get("stok") or 0) < MIN_STOK_IKLAN
        if p in ("rugi", "tidak_layak") or habis:
            aksi.append({"aksi": "jeda", "campaign_id": k["campaign_id"], "nama": k["nama"],
                         "alasan": "stok hampir habis" if habis and p not in ("rugi", "tidak_layak") else k["alasan"]})
            continue
        budget = float(k.get("budget") or budget_per_kampanye)
        if terpakai + budget > budget_harian:
            aksi.append({"aksi": "jeda", "campaign_id": k["campaign_id"], "nama": k["nama"],
                         "alasan": "melewati budget harian total"})
            continue
        terpakai += budget
        aksi.append({"aksi": "pertahankan", "campaign_id": k["campaign_id"], "nama": k["nama"],
                     "budget": budget, "alasan": k["alasan"]})

    layak = [c for c in kandidat
             if c.get("roas_impas") and c["roas_impas"] <= ROAS_IMPAS_MAKS
             and (c.get("stok") or 0) >= MIN_STOK_IKLAN
             and not c.get("punya_kampanye_berjalan")
             and not c.get("pernah_rugi")]
    # Terbukti laku dulu (iklan mempercepat yang sudah berjalan), lalu impas terendah.
    layak.sort(key=lambda c: (-(c.get("unit_30hari") or 0), c["roas_impas"]))
    for c in layak:
        if terpakai + budget_per_kampanye > budget_harian:
            break
        terpakai += budget_per_kampanye
        aksi.append({"aksi": "nyalakan", "item_id": c["item_id"], "nama": c["nama"],
                     "budget": budget_per_kampanye, "roas_impas": c["roas_impas"],
                     "alasan": (f"stok {c.get('stok')}, laku {c.get('unit_30hari') or 0}/30 hari, "
                                f"impas ROAS {c['roas_impas']:.1f}")})
    return {"budget_harian": budget_harian, "budget_terpakai": terpakai, "aksi": aksi,
            "ringkas": {a: sum(1 for x in aksi if x["aksi"] == a)
                        for a in ("pertahankan", "jeda", "nyalakan")}}
