"""Paket pipeline. Runner dimuat saat dipakai, bukan saat paket diimpor: modul ringan
`services.pipeline.utils` dipakai `repositories/clean_sales_repo`, dan memuat runner di sini
membuat impor melingkar (runner → clean_sales_repo → pipeline.utils → runner)."""

from .types import PipelineResult  # noqa: F401 — ringan, tanpa impor repositori

__all__ = ["run_pipeline", "run_reconcile", "run_recalculate_profit", "PipelineResult"]


def __getattr__(nama):
    if nama in ("run_pipeline", "run_reconcile", "run_recalculate_profit"):
        from services.pipeline import runner
        return getattr(runner, nama)
    raise AttributeError(nama)
