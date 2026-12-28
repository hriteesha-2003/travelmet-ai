"""T-410: the docs a new reader follows don't point at things that don't exist.

Links between docs resolve (anchors included), every `scripts/<name>.py` and
`npm run <script>` they name exists, the ADR index lists every record, and every final
decision of §25 is mapped to the records that hold it.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[4]
DOCS = [
    ROOT / "README.md",
    ROOT / "docs/architecture.md",
    ROOT / "docs/accessibility.md",
    ROOT / "docs/deploy.md",
    ROOT / "docs/security.md",
    ROOT / "docs/performance.md",
    ROOT / "docs/assumptions.md",
    ROOT / "docs/acceptance.md",
    ROOT / "docs/walkthrough.md",
    ROOT / "docs/adr/README.md",
    ROOT / "data/demo/README.md",
]
LINK = re.compile(r"\]\(([^)\s]+)\)")
SCRIPT = re.compile(r"scripts/([a-z_]+\.(?:py|mjs))")
NPM_RUN = re.compile(r"npm run ([a-z:]+)")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def anchors(path: Path) -> set[str]:
    return {
        slug(line.lstrip("#")) for line in path.read_text().splitlines() if line.startswith("#")
    }


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(doc: Path) -> None:
    broken = []
    for target in LINK.findall(doc.read_text()):
        if re.match(r"[a-z]+:", target) or target.startswith("<"):
            continue  # https:, mailto:, or a placeholder
        path, _, anchor = target.partition("#")
        resolved = (doc.parent / path).resolve() if path else doc
        if not resolved.exists():
            broken.append(target)
        elif anchor and resolved.suffix == ".md" and anchor not in anchors(resolved):
            broken.append(target)
    assert broken == []


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_named_scripts_exist(doc: Path) -> None:
    text = doc.read_text()
    scripts = {
        "py": ROOT / "apps/api/scripts",
        "mjs": ROOT / "apps/web/scripts",
    }
    missing = [s for s in SCRIPT.findall(text) if not (scripts[s.rsplit(".", 1)[1]] / s).exists()]
    npm = json.loads((ROOT / "apps/web/package.json").read_text())["scripts"]
    missing += [f"npm run {s}" for s in NPM_RUN.findall(text) if s not in npm]
    assert missing == []


def test_the_adr_index_lists_every_record() -> None:
    adr = ROOT / "docs/adr"
    records = sorted(p.name for p in adr.glob("[0-9][0-9][0-9][0-9]-*.md"))
    index = (adr / "README.md").read_text()
    listed = re.findall(r"^\| \[\d{4}\]\((\d{4}-[^)]+\.md)\)", index, re.MULTILINE)
    assert listed == records


def test_every_final_decision_of_section_25_is_recorded() -> None:
    """T-410 and §25: each decision row becomes an ADR, and the index says which."""
    blueprint = (ROOT / "docs/blueprint-v1.2.md").read_text()
    section = blueprint[blueprint.index("## 25.") : blueprint.index("## 26.")]
    decisions = re.findall(r"^\| (D-\d\d) \|", section, re.MULTILINE)
    index = (ROOT / "docs/adr/README.md").read_text()
    mapped = dict(re.findall(r"^\| (D-\d\d) \|.*\|(.*)\|$", index, re.MULTILINE))
    assert len(decisions) == 27
    assert sorted(mapped) == decisions
    assert all(re.search(r"\]\(\d{4}-", where) for where in mapped.values())
