import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x:y@localhost/z")
os.environ.setdefault("JWT_SECRET", "a" * 48)

from services.optimasi_listing import rapikan  # noqa: E402


def test_rapikan_bentuk_respons_tiktok():
    # Bentuk persis balasan 25 Nov 2026 untuk Begonia.
    p = {"id": "1", "diagnoses": [{"field": "IMAGE", "suggestion": {"smart_texts": []},
                                   "diagnosis_results": [{"code": "MAIN_IMG_NUMBER_LESS_THAN_FIVE",
                                                          "how_to_solve": "Unggah min. 5 gambar."}]}]}
    assert rapikan(p) == [{"bagian": "IMAGE", "kode": "MAIN_IMG_NUMBER_LESS_THAN_FIVE",
                           "cara": "Unggah min. 5 gambar.", "saran": []}]
    assert rapikan({"id": "2", "diagnoses": []}) == []
