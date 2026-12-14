"""
Prediksi omzet bulan berjalan: ansambel beberapa model, dibobot dari akurasi uji mundur.

Kenapa harian, bukan bulanan: riwayat bulanan hanya ±57 titik — model pohon dan
SARIMAX akan menghafal (overfit). Harian memberi ±1.700 titik dan menangkap pola
yang benar-benar menggerakkan toko: hari dalam minggu, gajian, tanggal kembar
(11.11), dan Ramadan/Lebaran yang bergeser ±11 hari tiap tahun (pola "bulan yang
sama tahun lalu" meleset karena itu).

Prediksi bulan ini = omzet nyata s/d kemarin + ramalan sisa hari.

Model:
  - sarimax : SARIMAX mingguan + variabel kalender (statsmodels)
  - gboost  : gradient boosting (setara XGBoost) atas fitur kalender + level
  - rforest : random forest, fitur sama
  - musiman : hari yang sama tahun lalu × rasio pertumbuhan 28 hari terakhir
  - laju    : laju 14 hari terakhir × pola hari-dalam-minggu
  - +iklan  : varian SARIMAX/boosting/forest dengan biaya iklan bulan sebelumnya
Bobot ansambel = 1/galat² uji mundur 6 bulan terakhir (model > 1,5× galat terbaik dibuang), diuji pada tanggal yang sama
dengan hari ini (data s/d kemarin diketahui). Galat ansambel dilaporkan apa adanya.
"""
from __future__ import annotations

import logging
import math
import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Idul Fitri di Indonesia; Ramadan = 30 hari sebelumnya.
LEBARAN = [date(2022, 5, 2), date(2023, 4, 22), date(2024, 4, 10), date(2025, 3, 31),
           date(2026, 3, 20), date(2027, 3, 10), date(2028, 2, 27)]

BULAN_UJI = 6


def _kalender(idx: pd.DatetimeIndex) -> pd.DataFrame:
    hari = idx.day.values
    akhir = idx.days_in_month.values
    leb = np.array([min(((l - d.date()).days for l in LEBARAN if (l - d.date()).days >= -10),
                        default=999) for d in idx])
    return pd.DataFrame({
        "dow": idx.dayofweek.values,
        "tgl": hari,
        "bulan": idx.month.values,
        "gajian": ((hari >= 25) | (hari <= 2)).astype(int),
        "kembar": (hari == idx.month.values).astype(int),
        "akhir_bulan": (akhir - hari <= 2).astype(int),
        "ramadan": ((leb > 0) & (leb <= 30)).astype(int),
        "jelang_lebaran": ((leb > 0) & (leb <= 14)).astype(int),
        "pasca_lebaran": ((leb <= 0) & (leb >= -10)).astype(int),
    }, index=idx)


def _iklan_harian(idx: pd.DatetimeIndex, iklan: dict[str, float] | None) -> np.ndarray:
    """Biaya iklan BULAN SEBELUMNYA per hari (log). Bulan berjalan belum tercatat
    (biaya GMV masuk lewat settlement), jadi yang dipakai hanya yang sudah diketahui."""
    if not iklan:
        return np.zeros(len(idx))
    sebelum = (idx.to_period("M") - 1).strftime("%Y-%m")
    return np.log1p(np.array([iklan.get(b, 0.0) / 30 for b in sebelum]))


def _fitur(y: pd.Series, idx: pd.DatetimeIndex, jeda: int, iklan: dict[str, float] | None = None) -> pd.DataFrame:
    """Kalender + level omzet (rata-rata 14 & 28 hari, berjeda `jeda` = jarak ramalan
    terjauh, supaya fitur saat latih sama tersedianya dengan saat meramal) + tren."""
    log_y = np.log1p(y)
    level = log_y.rolling(28, min_periods=14).mean().shift(jeda)
    level14 = log_y.rolling(14, min_periods=7).mean().shift(jeda)
    f = _kalender(idx)
    f["level"] = level.reindex(idx).values
    f["level14"] = level14.reindex(idx).values
    f["t"] = (idx - pd.Timestamp("2022-01-01")).days.values
    if iklan is not None:
        f["iklan"] = _iklan_harian(idx, iklan)
    return f


def _model_pohon(jenis: str):
    if jenis == "gboost":
        from sklearn.ensemble import HistGradientBoostingRegressor
        return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_depth=4,
                                             l2_regularization=1.0, random_state=0)
    from sklearn.ensemble import RandomForestRegressor
    return RandomForestRegressor(n_estimators=300, min_samples_leaf=5, random_state=0, n_jobs=1)


def _ramal_pohon(y: pd.Series, target: pd.DatetimeIndex, jenis: str,
                 iklan: dict[str, float] | None = None) -> np.ndarray:
    idx_semua = y.index.union(target)
    seri = y.reindex(idx_semua)
    f = _fitur(seri, idx_semua, max(1, (target[-1] - y.index[-1]).days), iklan)
    latih = f.loc[y.index].dropna()
    m = _model_pohon(jenis)
    m.fit(latih.values, np.log1p(y.loc[latih.index].values))
    uji = f.loc[target].ffill().bfill()
    return np.clip(np.expm1(m.predict(uji.values)), 0, None)


def _ramal_sarimax(y: pd.Series, target: pd.DatetimeIndex,
                   iklan: dict[str, float] | None = None) -> np.ndarray:
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    y = y.iloc[-540:]                       # ±1,5 tahun cukup untuk pola mingguan; lebih panjang = lambat
    kol = ["gajian", "kembar", "ramadan", "jelang_lebaran", "pasca_lebaran"]
    ex_latih = _kalender(y.index)[kol].astype(float)
    ex_uji = _kalender(target)[kol].astype(float)
    if iklan is not None:
        ex_latih["iklan"] = _iklan_harian(y.index, iklan)
        ex_uji["iklan"] = _iklan_harian(target, iklan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hasil = SARIMAX(np.log1p(y.values), exog=ex_latih.values, order=(1, 1, 1),
                        seasonal_order=(1, 0, 1, 7), trend="n",
                        enforce_stationarity=False, enforce_invertibility=False
                        ).fit(disp=False, maxiter=60)
    return np.clip(np.expm1(hasil.forecast(len(target), exog=ex_uji.values)), 0, None)


def _ramal_musiman(y: pd.Series, target: pd.DatetimeIndex) -> np.ndarray:
    akhir = y.index[-1]
    kini = y.loc[akhir - pd.Timedelta(days=27):].sum()
    lalu = y.reindex(pd.date_range(akhir - pd.Timedelta(days=27 + 364), akhir - pd.Timedelta(days=364))).sum()
    rasio = min(max(kini / lalu, 0.3), 3.0) if lalu > 0 else 1.0
    tahun_lalu = y.reindex(target - pd.Timedelta(days=364)).fillna(y.iloc[-28:].mean()).values
    return tahun_lalu * rasio


def _ramal_laju(y: pd.Series, target: pd.DatetimeIndex) -> np.ndarray:
    laju = y.iloc[-14:].mean()
    pola = y.iloc[-182:].groupby(y.index[-182:].dayofweek).mean()
    pola = (pola / pola.mean()).reindex(range(7)).fillna(1.0)
    return laju * pola.loc[target.dayofweek].values


def _daftar_model(iklan: dict[str, float] | None) -> dict:
    model = {
        "laju": _ramal_laju,
        "sarimax": _ramal_sarimax,
        "gboost": lambda y, t: _ramal_pohon(y, t, "gboost"),
        "rforest": lambda y, t: _ramal_pohon(y, t, "rforest"),
        "musiman": _ramal_musiman,
    }
    if iklan:
        model |= {
            "sarimax+iklan": lambda y, t: _ramal_sarimax(y, t, iklan),
            "gboost+iklan": lambda y, t: _ramal_pohon(y, t, "gboost", iklan),
            "rforest+iklan": lambda y, t: _ramal_pohon(y, t, "rforest", iklan),
        }
    return model


def _awal_bulan(d: date, mundur: int = 0) -> date:
    m = d.month - mundur
    y = d.year
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def _akhir_bulan(awal: date) -> date:
    return (pd.Timestamp(awal) + pd.offsets.MonthEnd(0)).date()


def ramal(harian: pd.Series, hari_ini: date, iklan: dict[str, float] | None = None) -> dict:
    y = harian.astype(float).copy()
    y.index = pd.DatetimeIndex(y.index)
    y = y.asfreq("D", fill_value=0.0)
    y = y.loc[: pd.Timestamp(hari_ini - timedelta(days=1))]

    # Uji mundur pada posisi yang SAMA dengan hari ini: di tiap bulan sebelumnya,
    # data s/d (tanggal hari ini − 1) diketahui, sisa bulan diramal, lalu total
    # bulan (nyata + ramalan) dibandingkan dengan total sebenarnya.
    MODEL = _daftar_model(iklan)
    galat: dict[str, list[float]] = {k: [] for k in MODEL}
    uji_ansambel: list[tuple[dict, float]] = []
    for i in range(BULAN_UJI, 0, -1):
        awal = _awal_bulan(hari_ini, i)
        akhir = _akhir_bulan(awal)
        asal = min(awal.replace(day=min(hari_ini.day, akhir.day)), akhir)
        target = pd.date_range(asal, akhir)
        latih = y.loc[: pd.Timestamp(asal - timedelta(days=1))]
        sudah = float(y.loc[pd.Timestamp(awal): pd.Timestamp(asal - timedelta(days=1))].sum())
        aktual = float(y.loc[pd.Timestamp(awal): pd.Timestamp(akhir)].sum())
        if len(latih) < 400 or aktual <= 0:
            continue
        ramalan = {}
        for nama, fn in MODEL.items():
            try:
                ramalan[nama] = sudah + float(fn(latih, target).sum())
                galat[nama].append(abs(ramalan[nama] - aktual) / aktual)
            except Exception as e:                       # satu model gagal ≠ prediksi gagal
                logger.warning("model %s gagal di uji %s: %s", nama, awal, str(e)[:120])
        uji_ansambel.append((ramalan, aktual))

    mape = {k: float(np.mean(v)) for k, v in galat.items() if v}
    if not mape:
        return {"cukup_data": False}
    # Model yang galatnya > 1,5× model terbaik hanya menyeret ansambel; sisanya dibobot 1/galat².
    terbaik = min(mape.values())
    bobot_mentah = {k: 1 / max(v, 0.03) ** 2 for k, v in mape.items() if v <= 1.5 * max(terbaik, 0.03)}
    total = sum(bobot_mentah.values())
    bobot = {k: v / total for k, v in bobot_mentah.items()}

    galat_ans = []
    for ramalan, aktual in uji_ansambel:
        ada = {k: v for k, v in ramalan.items() if k in bobot}
        if ada:
            b = sum(bobot[k] for k in ada)
            galat_ans.append(abs(sum(bobot[k] * v for k, v in ada.items()) / b - aktual) / aktual)

    awal = _awal_bulan(hari_ini)
    sisa = pd.date_range(max(pd.Timestamp(hari_ini), pd.Timestamp(awal)), _akhir_bulan(awal))
    nyata = float(y.loc[pd.Timestamp(awal):].sum())
    per_model = {}
    for nama in bobot:
        try:
            per_model[nama] = float(MODEL[nama](y, sisa).sum()) if len(sisa) else 0.0
        except Exception as e:
            logger.warning("model %s gagal: %s", nama, str(e)[:120])
    if not per_model:
        return {"cukup_data": False, "forecast": None, "message": "Semua model gagal membuat prediksi"}
    b = sum(bobot[k] for k in per_model) or 1
    ramalan_sisa = sum(bobot[k] * v for k, v in per_model.items()) / b

    hari_bulan = (_akhir_bulan(awal) - awal).days + 1
    porsi_sisa = len(sisa) / hari_bulan
    g = float(np.percentile(galat_ans, 80)) if galat_ans else 0.3
    # Bagian yang sudah terjadi tidak punya galat; rentang hanya untuk sisa hari.
    rentang = ramalan_sisa * g if porsi_sisa > 0 else 0.0
    mid = nyata + ramalan_sisa
    return {
        "cukup_data": True,
        "bulan": awal.strftime("%Y-%m"),
        "mid": mid,
        "low": max(nyata, mid - rentang),
        "high": mid + rentang,
        "nyata_sejauh_ini": nyata,
        "hari_tersisa": len(sisa),
        "galat_ansambel_pct": round(100 * float(np.mean(galat_ans)), 1) if galat_ans else None,
        "model": [{"nama": k, "bobot": round(bobot[k], 3), "galat_pct": round(100 * mape[k], 1)}
                  for k in sorted(bobot, key=lambda k: -bobot[k])],
    }


def keyakinan(galat_pct: float | None) -> str:
    if galat_pct is None or math.isnan(galat_pct):
        return "low"
    return "high" if galat_pct < 12 else "medium" if galat_pct < 25 else "low"
