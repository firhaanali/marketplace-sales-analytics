import re
from pathlib import Path

from config.settings import Settings

CONTOH = Path(__file__).resolve().parent.parent / ".env.example"


def test_env_example_lists_every_setting():
    listed = set(re.findall(r"^#?\s?([A-Z][A-Z0-9_]+)=", CONTOH.read_text(), re.M))
    assert listed == set(Settings.model_fields)
