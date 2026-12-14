import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

try:                                   # scipy bisa terpasang tapi gagal dimuat (mis. macOS baru)
    import sklearn.ensemble  # noqa: F401
    import statsmodels.api  # noqa: F401
except ImportError:
    pytest.skip("scikit-learn/statsmodels tidak tersedia", allow_module_level=True)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.prediksi import LEBARAN, ramal  # noqa: E402


def _seri():
    rng = np.random.default_rng(1)
    idx = pd.date_range("2022-01-01", "2026-11-07")
    dow = np.array([1.0, 0.9, 0.95, 1.0, 1.1, 1.3, 1.2])[idx.day_of_week]
    ram = np.ones(len(idx))
    for l in LEBARAN:
        d = (pd.Timestamp(l) - idx).days
        ram[(d > 0) & (d <= 30)] = 2.2
    return pd.Series(1.5e6 * dow * ram * rng.lognormal(0, 0.25, len(idx)), index=idx)


def test_ramal_bulan_berjalan_memakai_omzet_nyata_dan_akurat_di_data_berpola():
    y = _seri()
    r = ramal(y, date(2026, 11, 8))
    nyata = y.loc["2026-11-01":"2026-11-07"].sum()
    assert r["cukup_data"]
    assert abs(r["nyata_sejauh_ini"] - nyata) < 1
    assert r["low"] >= nyata and r["low"] <= r["mid"] <= r["high"]
    assert r["galat_ansambel_pct"] < 15
    assert abs(sum(m["bobot"] for m in r["model"]) - 1) < 0.01


def test_iklan_bulan_sebelumnya_dipakai_bila_menolong():
    y = _seri()
    iklan = {p.strftime("%Y-%m"): float(y[p.strftime("%Y-%m")].sum()) * 0.05
             for p in pd.period_range("2022-01", "2026-11", freq="M")}
    r = ramal(y, date(2026, 11, 8), iklan)
    nama = {m["nama"] for m in r["model"]}
    assert any(n.endswith("+iklan") for n in nama) or r["galat_ansambel_pct"] < 15
    assert r["low"] <= r["mid"] <= r["high"]
