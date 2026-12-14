"""
Kalender iklan — tanggal & jam mana yang layak dinyalakan, dari pola nyata.

Anggaran terbatas berarti iklan tidak bisa menyala tiap hari, jadi hari yang
dipilih harus hari yang benar-benar ramai. Skor tiap TANGGAL diturunkan dari
penjualan yang sudah settle (fee pasti), dinormalkan per berapa kali tanggal itu
muncul dalam rentang data — tanpa itu tanggal 31 selalu terlihat sepi semata
karena lebih jarang ada.

Event (harbolnas/tanggal kembar, libur nasional, periode gajian) menaikkan skor
lewat `event_calendar`, sehingga tanggal penting ikut terjaring walau riwayatnya
biasa saja — mis. 10.10 yang belum pernah terjadi di data.

Jam dipilih dengan mempertimbangkan SUMBER penjualan: jam 19:00 memang paling
ramai, tapi ~92% dari affiliate — beriklan di sana sebagian besar membayari
penjualan yang tetap terjadi. Jam yang porsi organiknya tinggi (17-18, 22-23)
justru tempat iklan menambah sesuatu yang nyata.

CATATAN OPERASIONAL: GMV Max di Seller Center tidak punya penjadwalan per jam,
hanya anggaran harian. Jendela jam di sini BUKAN saklar manual — lupa mematikan
iklan lebih mahal daripada meleset jam. Anggaran harian sudah jadi pagarnya.
Tanggal berdempetan digabung jadi `blok` supaya jumlah nyala-mati sesedikit
mungkin, dan satu campaign di-pause/resume (bukan dibuat baru) agar fase
belajarnya tidak terulang tiap blok.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.event_calendar import events_for

BOBOT_EVENT = {
    "harbolnas": 0.45,
    "lebaran":   0.45,
    "libur":     0.20,
    "payday":    0.15,
}

# Pola tiap marketplace BERBEDA nyata — mis. tanggal 25 adalah tanggal
# TERSEPI di TikTok tapi TERAMAI di Shopee (pembeli Shopee yang gajian tgl 25).
# Karena itu kalender harus dihitung per marketplace, bukan digabung.
BASE_FILTER = "coalesce(is_fake_order, false) = false and settlement_status = 'lunas'"


def _filter(marketplace: str) -> str:
    if marketplace == "all":
        return BASE_FILTER
    return f"marketplace = '{marketplace}' and {BASE_FILTER}"


async def _skor_per_tanggal(db: AsyncSession, hari_data: int,
                            marketplace: str = "tiktok") -> dict[int, dict]:
    FILTER = _filter(marketplace)
    rows = (await db.execute(text(f"""
      with rentang as (
        select d::date tgl from generate_series(
          (now() - make_interval(days => :hari))::date, now()::date, '1 day') d
      ),
      muncul as (select extract(day from tgl)::int t, count(*) n from rentang group by 1),
      jual as (
        select extract(day from paid_time at time zone 'Asia/Jakarta')::int t,
               count(*) n, sum(net_sales) omzet,
               count(*) filter (where affiliate_commission < 0) aff
        from clean_sales
        where {FILTER} and paid_time >= now() - make_interval(days => :hari)
        group by 1
      )
      select m.t as tgl,
             coalesce(j.n, 0)::numeric / m.n              as order_hari,
             coalesce(j.omzet, 0)::numeric / m.n          as omzet_hari,
             coalesce(j.aff, 0)::numeric / nullif(j.n, 0) as rasio_aff
      from muncul m left join jual j on j.t = m.t
      order by 1
    """), {"hari": hari_data})).all()

    if not rows:
        return {}
    puncak = max(float(r.order_hari) for r in rows) or 1.0
    return {
        int(r.tgl): {
            "order_hari": round(float(r.order_hari), 1),
            "omzet_hari": round(float(r.omzet_hari)),
            "aff_pct": round(float(r.rasio_aff or 0) * 100),
            "skor_jual": float(r.order_hari) / puncak,
        }
        for r in rows
    }


async def _jam_organik(db: AsyncSession, hari_data: int,
                       marketplace: str = "tiktok") -> list[dict]:
    """Per jam: berapa affiliate vs organik (baris fee pasti saja).

    Baris `belum_turun` punya affiliate_commission kosong — kalau ikut dihitung
    ia tersamar jadi 'organik' dan menggeser kesimpulan jam.
    """
    FILTER = _filter(marketplace)
    rows = (await db.execute(text(f"""
      select extract(hour from paid_time at time zone 'Asia/Jakarta')::int jam,
             count(*) filter (where affiliate_commission < 0) aff,
             count(*) filter (where coalesce(affiliate_commission, 0) = 0) org
      from clean_sales
      where {FILTER} and paid_time >= now() - make_interval(days => :hari)
      group by 1 order by 1
    """), {"hari": hari_data})).all()
    return [{"jam": int(r.jam), "aff": int(r.aff), "organik": int(r.org)} for r in rows]


def _jendela_jam(per_jam: list[dict], panjang: int = 7) -> dict:
    """Jendela `panjang` jam berturut yang paling banyak menangkap pembeli ORGANIK.

    Organik dipakai sebagai tolok ukur karena itulah yang benar-benar ditambah
    iklan; penjualan affiliate tetap terjadi tanpa dibayari iklan.
    """
    if not per_jam:
        return {"mulai": 16, "selesai": 23, "organik": 0}
    per = {x["jam"]: x for x in per_jam}
    terbaik, skor = 16, -1
    for mulai in range(0, 24 - panjang + 1):
        total = sum(per.get(j, {}).get("organik", 0) for j in range(mulai, mulai + panjang))
        if total > skor:
            terbaik, skor = mulai, total
    return {"mulai": terbaik, "selesai": terbaik + panjang - 1, "organik": skor}


async def susun_kalender(
    db: AsyncSession,
    bulan: str | None = None,
    budget_bulanan: int = 1_500_000,
    hari_aktif: int = 8,
    hari_data: int = 180,
    marketplace: str = "tiktok",
) -> dict:
    hari_ini = date.today()
    if bulan:
        th, bl = (int(x) for x in bulan.split("-"))
    else:
        th, bl = hari_ini.year, hari_ini.month

    awal = date(th, bl, 1)
    akhir = date(th + (bl == 12), (bl % 12) + 1, 1) - timedelta(days=1)

    skor_tgl = await _skor_per_tanggal(db, hari_data, marketplace)
    per_jam = await _jam_organik(db, hari_data, marketplace)
    jendela = _jendela_jam(per_jam)

    hari: list[dict] = []
    d = awal
    while d <= akhir:
        ev = await events_for(d)
        bonus = max((BOBOT_EVENT.get(k, 0) for k, _ in ev), default=0.0)
        dasar = skor_tgl.get(d.day, {})
        hari.append({
            "tanggal": d.isoformat(),
            "hari_ke": d.day,
            "dow": d.isoweekday(),
            "skor": round(dasar.get("skor_jual", 0) + bonus, 3),
            "order_hari": dasar.get("order_hari", 0),
            "omzet_hari": dasar.get("omzet_hari", 0),
            "aff_pct": dasar.get("aff_pct", 0),
            "events": [{"jenis": k, "label": v} for k, v in ev],
            "lampau": d < hari_ini,
        })
        d += timedelta(days=1)

    # Pilih hari beriklan dari skor tertinggi; hari yang sudah lewat tidak
    # dipilih supaya anggaran tidak "terpakai" pada tanggal yang mustahil.
    kandidat = sorted(
        (h for h in hari if not h["lampau"]),
        key=lambda h: h["skor"], reverse=True,
    )[:hari_aktif]
    terpilih = {h["tanggal"] for h in kandidat}
    per_hari = round(budget_bulanan / hari_aktif) if hari_aktif else 0

    for h in hari:
        h["iklan"] = h["tanggal"] in terpilih
        h["budget"] = per_hari if h["iklan"] else 0

    # Kelompokkan tanggal berdempetan jadi satu blok. Beriklan 8 hari terpisah
    # berarti 16 kali nyala-mati; kalau berdempetan, cukup 5 kali. Lupa mematikan
    # jauh lebih mahal daripada meleset jam, jadi sedikit sentuhan = lebih aman.
    blok: list[dict] = []
    for h in hari:
        if not h["iklan"]:
            continue
        if blok and blok[-1]["_next"] == h["hari_ke"]:
            blok[-1]["sampai"] = h["tanggal"]
            blok[-1]["hari"] += 1
            blok[-1]["_next"] = h["hari_ke"] + 1
        else:
            blok.append({"dari": h["tanggal"], "sampai": h["tanggal"],
                         "hari": 1, "_next": h["hari_ke"] + 1})
    for b in blok:
        b["budget"] = per_hari * b["hari"]
        b.pop("_next")

    besok = (hari_ini + timedelta(days=1)).isoformat()
    return {
        "blok": blok,
        "bulan": f"{th:04d}-{bl:02d}",
        "hari": hari,
        "jam": {
            "mulai": f"{jendela['mulai']:02d}:00",
            "selesai": f"{jendela['selesai']:02d}:59",
            "alasan": (
                "Jendela ini menangkap pembeli organik terbanyak, bagian yang "
                "benar-benar ditambah iklan. Penjualan affiliate tetap terjadi "
                "tanpa dibayari iklan."
            ),
        },
        "per_jam": per_jam,
        "budget_bulanan": budget_bulanan,
        "hari_aktif": hari_aktif,
        "budget_per_hari": per_hari,
        "besok_iklan": besok in terpilih,
        "besok": besok,
        "hari_data": hari_data,
        "marketplace": marketplace,
        # Data tipis membuat pola per-tanggal gampang jadi kebetulan belaka.
        "data_tipis": sum(h.get("order_hari", 0) for h in skor_tgl.values()) < 60,
    }


# Jam WIB pengingat dikirim — sore, supaya seller masih sempat menyiapkan iklan.
JAM_INGAT_WIB = 19
_sudah_diingatkan: set[str] = set()


async def ingatkan_iklan_besok(db: AsyncSession, force: bool = False) -> dict:
    from services.warta import peringatan

    wib = datetime.now(timezone(timedelta(hours=7)))
    kunci = wib.date().isoformat()
    if not force:
        if wib.hour != JAM_INGAT_WIB:
            return {"sent": False, "reason": f"belum jam {JAM_INGAT_WIB} WIB"}
        if kunci in _sudah_diingatkan:
            return {"sent": False, "reason": "sudah diingatkan hari ini"}

    rencana = await susun_kalender(db)
    if not rencana["besok_iklan"] and not force:
        return {"sent": False, "reason": "besok bukan hari beriklan"}

    besok = rencana["besok"]
    info = next((h for h in rencana["hari"] if h["tanggal"] == besok), None)
    ev = ", ".join(e["label"] for e in (info or {}).get("events", []))
    from services.teks_id import tanggal
    jam = rencana["jam"]
    teks = (
        f"Besok, {tanggal(besok, tahun=False)}, termasuk hari ramai"
        + (f" ({ev})" if ev else "") + ". "
        f"Nyalakan iklan pukul {jam['mulai'].replace(':', '.')} sampai {jam['selesai'].replace(':', '.')} "
        f"dengan anggaran Rp{rencana['budget_per_hari']:,}. "
        f"Biasanya ada {(info or {}).get('order_hari', 0)} pesanan per hari di tanggal ini."
        "\n\nMatikan lagi setelah jamnya lewat supaya anggaran tidak terbuang."
    ).replace(",", ".")
    ok = await peringatan("Besok hari beriklan", teks, url="/iklan?tab=kalender")
    if ok:
        _sudah_diingatkan.add(kunci)
    return {"sent": ok, "tanggal": besok}
