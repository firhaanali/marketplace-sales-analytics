"""Shop-specific values live in config/profil.py (docs/RANCANGAN-MULTI-TENANT.md, step F1). Code elsewhere must not
spell the shop's name; kemampuan_api.py is the private evidence catalogue and is exempt."""
import ast
import pathlib

from config import profil
from services.merek import buang_merek, nama_model

AKAR = pathlib.Path(__file__).resolve().parent.parent
BEBAS = {"profil.py", "kemampuan_api.py"}


def test_brand_stripped_with_either_apostrophe():
    assert nama_model("TOKO CONTOH Azalea | Setelan") == "Azalea"
    assert buang_merek("TOKO CONTOH \"Kamboja\" Inner Dress") == "\"Kamboja\" Inner Dress"
    assert nama_model("VIOLET CAPE x JOOL | Blouse") == "VIOLET CAPE x JOOL"


def test_profile_feeds_settings_defaults():
    from config.settings import Settings
    bawaan = Settings.model_fields
    assert bawaan["ALARM_RUGI_ABAIKAN"].default == profil.ALARM_RUGI_ABAIKAN
    assert bawaan["EMAIL_PENGIRIM"].default == profil.EMAIL_PENGIRIM


def test_no_shop_name_outside_the_profile():
    nama = profil.NAMA_TOKO.lower().replace("'", "").replace("’", "")
    temuan = []
    for p in [*(AKAR / "services").rglob("*.py"), *(AKAR / "api").rglob("*.py"), *(AKAR / "config").rglob("*.py"),
              AKAR / "main.py"]:
        if p.name in BEBAS:
            continue
        pohon = ast.parse(p.read_text())
        bebas: set[int] = set()
        for n in ast.walk(pohon):
            badan = getattr(n, "body", None)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and badan \
                    and isinstance(badan[0], ast.Expr) and isinstance(badan[0].value, ast.Constant):
                bebas.add(id(badan[0].value))
        for n in ast.walk(pohon):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in bebas \
                    and nama in n.value.lower().replace("'", "").replace("’", ""):
                temuan.append(f"{p.relative_to(AKAR)}:{n.lineno}")
    assert temuan == []
