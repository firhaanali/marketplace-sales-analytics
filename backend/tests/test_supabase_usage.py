from datetime import datetime, timezone

import httpx

from services.supabase_usage import _izin_kurang, baca_metrik, peringatan, ref_proyek, ringkas_egress, tambah_sampel

_REF = "abcdefghijklmnopqrst"

_METRIK = f"""# HELP node_network_transmit_bytes_total Network device statistic transmit_bytes.
# TYPE node_network_transmit_bytes_total counter
node_network_transmit_bytes_total{{device="eth0",supabase_project_ref="{_REF}"}} 1.5e+09
node_network_transmit_bytes_total{{device="lo",supabase_project_ref="{_REF}"}} 9e+09
node_filesystem_size_bytes{{device="/dev/nvme1n1",fstype="ext4",mountpoint="/data"}} 2e+09
node_filesystem_avail_bytes{{device="/dev/nvme1n1",fstype="ext4",mountpoint="/data"}} 1.5e+09
node_filesystem_size_bytes{{device="/dev/root",fstype="ext4",mountpoint="/"}} 1e+10
"""


def _t(hari, jam=0):
    return datetime(2026, 12, hari, jam, tzinfo=timezone.utc)


def test_ref_from_session_pooler_user():
    assert ref_proyek(f"postgresql://postgres.{_REF}:pw@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres") == _REF
    assert ref_proyek("postgresql+asyncpg://u:p@localhost/db") is None


def test_metrics_skip_loopback_and_read_data_disk():
    m = baca_metrik(_METRIK)
    assert m["terkirim"] == 1.5e9
    assert m["perangkat"] == {"eth0": 1.5e9}
    assert m["disk_persen"] == 25.0
    assert baca_metrik("")["terkirim"] is None


def test_samples_add_deltas_and_survive_counter_reset():
    s = tambah_sampel(None, 1e9, _t(12, 12))
    assert s["bytes"] == 0
    s = tambah_sampel(s, 1.4e9, _t(12, 13))
    assert s["bytes"] == 0.4e9
    s = tambah_sampel(s, 0.1e9, _t(12, 14))        # host restarted: counter back near zero
    assert round(s["bytes"]) == round(0.5e9)


def test_new_month_starts_from_zero():
    s = tambah_sampel({"bulan": "2026-12", "bytes": 4e9, "counter": 10e9,
                       "sejak": _t(1).isoformat(), "terakhir": _t(31, 23).isoformat()},
                      10.2e9, datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc))
    assert s["bulan"] == "2027-01" and round(s["bytes"]) == round(0.2e9)
    assert s["sejak"].startswith("2027-01-01T00:00")


def test_projection_needs_a_day_of_data():
    s = {"bulan": "2026-12", "bytes": 0.2e9, "counter": 1, "sejak": _t(12, 12).isoformat(), "terakhir": _t(12, 20).isoformat()}
    assert ringkas_egress(s, _t(12, 20))["proyeksi_gb"] is None
    s = {**s, "terakhir": _t(14, 12).isoformat()}   # 0.2 GB over 2 days → 3.1 GB over 31 days
    assert ringkas_egress(s, _t(14, 12))["proyeksi_gb"] == 3.1
    assert ringkas_egress(s, datetime(2027, 1, 2, tzinfo=timezone.utc)) is None


def test_warnings_only_past_80_percent():
    aman = {"db_mb": 224.0, "disk_persen": 30.0, "egress": {"gb": 1.0, "proyeksi_gb": 3.1}}
    assert peringatan(aman) == []
    bahaya = {"db_mb": 410.0, "disk_persen": 81.0, "egress": {"gb": 2.0, "proyeksi_gb": 4.5}}
    assert len(peringatan(bahaya)) == 3


def test_rejected_token_is_reported_but_timeouts_are_not():
    dasar = {"db_mb": 224.0, "disk_persen": None, "egress": None}
    assert len(peringatan({**dasar, "galat": "HTTP 401"})) == 1
    assert peringatan({**dasar, "galat": "ReadTimeout"}) == []
    assert len(peringatan({**dasar, "galat": "HTTP 403, izin kurang: analytics_logs_read"})) == 1


def test_missing_permissions_keep_only_permission_names():
    r = httpx.Response(403, json={"message": "<b>x</b>", "missing_permissions": ["analytics_logs_read", "<script>"]})
    assert _izin_kurang(r) == "analytics_logs_read"
    assert _izin_kurang(httpx.Response(403, text="not json")) is None
