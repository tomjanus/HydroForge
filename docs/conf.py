"""Sphinx configuration for HydroForge documentation."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

project = "HydroForge"
copyright = "2026, HydroForge contributors"
author = "HydroForge contributors"
release = "1.0.1"

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.mathjax",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
]

source_suffix = {
    ".md": "markdown",
    ".rst": "restructuredtext",
}
root_doc = "index"
myst_heading_anchors = 3
myst_enable_extensions = ["dollarmath"]
autodoc_typehints = "description"
autodoc_member_order = "bysource"
# Public mapping modules catch absent optional solvers themselves. Mock their
# third-party imports as well so autodoc never initializes solver runtimes.
autodoc_mock_imports = ["ptsnet", "tsnetplus"]

# These verified DOI/GitHub targets sometimes reject Sphinx's linkcheck
# requests with HTTP 403/rate limits. Keep all other external and every
# internal/local link subject to normal link checking.
linkcheck_ignore = [
    r"^https://doi\.org/10\.1080/01621459\.2012\.762328/?$",
    r"^https://doi\.org/10\.1080/00401706\.1979\.10489755/?$",
    r"^https://doi\.org/10\.1080/03610918208812265/?$",
    r"^https://github\.com/tomjanus/HydroForge/(?:blob|tree|pull|issues)/",
    r"^https://github\.com/tomjanus/ptsnet/(?:blob|tree)/",
]

exclude_patterns = [
    "_build",
    "README.md",
    "agents/**",
    "internal/**",
]

html_theme = "sphinx_rtd_theme"
html_title = "HydroForge Documentation"
html_static_path: list[str] = []
