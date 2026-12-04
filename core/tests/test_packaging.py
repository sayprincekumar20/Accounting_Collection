import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_data_file_the_code_reads_is_shipped_in_the_package():
    shipped = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"][
        "app"
    ]
    assert "agent/*.md" in shipped and "assets/*.png" in shipped
    assert list((ROOT / "app" / "agent").glob("*.md"))
