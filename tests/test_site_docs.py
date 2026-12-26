"""Raw HTML of the documentation pages is not rewritten by MkDocs: its relative
paths must be valid from the published address, one folder below the page."""
import posixpath
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "site_docs"


def test_html_paths_resolve_from_the_published_page():
    broken = []
    for page in DOCS.glob("*.md"):
        folder = "/" if page.stem == "index" else f"/{page.stem}/"
        for target in re.findall(r'\b(?:src|href|poster)="([^"#]+)', page.read_text(encoding="utf-8")):
            if "://" not in target and not (DOCS / posixpath.normpath(folder + target).lstrip("/")).is_file():
                broken.append(f"{page.name}: {target}")
    assert not broken
