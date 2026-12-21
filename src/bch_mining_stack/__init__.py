import sys
import tomllib
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent
project = (
    ROOT.parent if getattr(sys, "frozen", False) else ROOT.parents[1]
) / "pyproject.toml"
__version__ = (
    tomllib.loads(project.read_text("utf8"))["project"]["version"]
    if project.exists()
    else version("bch-mining-stack")
)
