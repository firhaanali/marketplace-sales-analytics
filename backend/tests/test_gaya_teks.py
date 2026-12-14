"""Text people read must not carry the AI-style ' — ' joint (owner feedback 14 Dec 2026). Applies to string
literals in services/, api/ and main.py; docstrings, comments and logger messages are for developers and exempt.
A lone '—' as an empty-value placeholder is fine."""
import ast
import pathlib

AKAR = pathlib.Path(__file__).resolve().parent.parent


def _pelanggaran() -> list[str]:
    hasil = []
    berkas = [*(AKAR / "services").rglob("*.py"), *(AKAR / "api").rglob("*.py"), AKAR / "main.py"]
    for p in berkas:
        pohon = ast.parse(p.read_text())
        bebas: set[int] = set()
        for n in ast.walk(pohon):
            badan = getattr(n, "body", None)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and badan \
                    and isinstance(badan[0], ast.Expr) and isinstance(badan[0].value, ast.Constant):
                bebas.add(id(badan[0].value))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "logger":
                bebas.update(id(a) for a in ast.walk(n))
        for n in ast.walk(pohon):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and " — " in n.value and id(n) not in bebas:
                hasil.append(f"{p.relative_to(AKAR)}:{n.lineno}")
    return hasil


def test_no_long_dash_joints_in_user_facing_strings():
    assert _pelanggaran() == []
