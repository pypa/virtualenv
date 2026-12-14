from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Final

from docutils import nodes
from sphinxcontrib.mermaid import mermaid

from virtualenv.version import __version__

if TYPE_CHECKING:
    from sphinx.application import Sphinx

company: Final[str] = "PyPA"
name = "virtualenv"
version = ".".join(__version__.split(".")[:2])
release = __version__
# Sphinx reads the variable named copyright, which shadows the builtin here
copyright: Final[str] = f"2007-{datetime.now(tz=timezone.utc).year}, {company}, PyPA"  # ruff:ignore[builtin-variable-shadowing]

extensions = [
    "sphinx_llm.txt",
    "sphinx.ext.autodoc",
    "sphinx.ext.autosectionlabel",
    "sphinx.ext.extlinks",
    "sphinx.ext.intersphinx",
    "sphinx_autodoc_typehints",
    "sphinx_copybutton",
    "sphinx_inline_tabs",
    "sphinxcontrib.mermaid",
    "sphinxcontrib.towncrier.ext",
]

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

towncrier_draft_autoversion_mode: Final[str] = "draft"
towncrier_draft_include_empty: Final[bool] = True
towncrier_draft_working_directory = Path(__file__).parent.parent

templates_path = []
unused_docs = []
source_suffix: Final[str] = ".rst"
exclude_patterns = ["_build", "changelog/*", "_draft.rst"]

main_doc: Final[str] = "index"
pygments_style = "default"
always_document_param_types: Final[bool] = True
project = name
today_fmt: Final[str] = "%B %d, %Y"

html_theme: Final[str] = "furo"
html_title, html_last_updated_fmt = project, datetime.now(tz=timezone.utc).isoformat()
pygments_style, pygments_dark_style = "sphinx", "monokai"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_js_files = ["mermaid-normalize.js", "rtd-search.js"]
# sphinxcontrib-mermaid defaults to whichever Mermaid its release shipped with; pin it so the upgrade workflow bumps it
mermaid_version = json.loads((Path(__file__).parents[1] / "tasks" / "ci-tools.json").read_text(encoding="utf-8"))[
    "mermaid"
]["version"]
# favicon is a simplified mark, not a vector copy of the logo PNG; see development.rst "Logo and branding"
html_favicon: Final[str] = "_static/virtualenv.svg"
html_theme_options = {
    "light_logo": "virtualenv.png",
    "dark_logo": "virtualenv.png",
    "sidebar_hide_name": True,
}
html_show_sourcelink: Final[bool] = False

autoclass_content: Final[str] = "both"  # Include __init__ in class documentation
autodoc_member_order: Final[str] = "bysource"
autosectionlabel_prefix_document: Final[bool] = True
autosectionlabel_maxdepth: Final[int] = 2

extlinks = {
    "issue": ("https://github.com/pypa/virtualenv/issues/%s", "#%s"),
    "pr": ("https://github.com/pypa/virtualenv/pull/%s", "PR #%s"),
    "pull": ("https://github.com/pypa/virtualenv/pull/%s", "PR #%s"),
    "user": ("https://github.com/%s", "@%s"),
    "pypi": ("https://pypi.org/project/%s", "%s"),
}


def setup(app) -> None:
    doc_tree = Path(app.doctreedir)
    for name in ("cli_interface", "reference/cli"):
        doctree = doc_tree / f"{name}.doctree"
        if doctree.exists():
            doctree.unlink()

    here = Path(__file__).parent
    if str(here) not in sys.path:
        sys.path.append(str(here))

    # render_cli sits beside conf.py, so it imports only after the path append above
    from render_cli import CliTable, literal_data  # ruff:ignore[import-outside-top-level]

    app.add_css_file("custom.css")
    app.add_directive(CliTable.name, CliTable)
    app.add_role("literal_data", literal_data)
    app.connect("doctree-resolved", _render_markdown_nodes)


def _render_markdown_nodes(app: Sphinx, tree: nodes.document, _docname: str) -> None:
    if app.builder.format != "markdown":
        return
    for diagram in tree.findall(mermaid):
        diagram.replace_self(nodes.literal_block("", diagram["code"], language="mermaid"))
    for label in tree.findall(nodes.label):
        if isinstance(label.parent, nodes.container) and label.parent.get("type") == "tab":
            label.replace_self(nodes.paragraph("", "", nodes.strong("", "", *label.children)))
    for separator in tree.findall(nodes.abbreviation):
        separator.replace_self(nodes.Text(separator.astext()))


markdown_http_base = os.environ.get("READTHEDOCS_CANONICAL_URL", "")
