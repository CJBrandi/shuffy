"""Every complete example in the guide is run as an app."""

import re
from pathlib import Path

import pytest
from helpers import write_app

DOCS = Path(__file__).resolve().parents[3] / "docs" / "apps"
EXAMPLES = [(f"{file.name} {i}", code) for file in sorted(DOCS.glob("*.md"))
            for i, code in enumerate(re.findall(r"```python\n(.*?)```", file.read_text(), re.S))]


def test_examples_were_found():
    assert len(EXAMPLES) == 8


def test_every_command_is_in_the_guide(capsys):
    from shuffy.cli import main
    with pytest.raises(SystemExit):
        main(["--help"])
    commands = re.search(r"\{(.*?)\}", capsys.readouterr().out)[1].split(",")
    guide = (DOCS / "README.md").read_text()
    assert len(commands) >= 7 and [c for c in commands if f"shuffy {c}" not in guide] == []


def test_the_app_list_of_this_repository_is_right(caplog):
    from shuffy.fetch import load_catalog
    load_catalog(str(DOCS.parents[1] / "catalog" / "index.json"))
    assert caplog.text == ""


@pytest.mark.parametrize("code", [c for _, c in EXAMPLES], ids=[n for n, _ in EXAMPLES])
def test_example_runs(rig, tmp_path, code):
    r = rig(write_app(tmp_path / "app", code))
    r.core.launch("test.demo")
    loading = r.shown[-1]
    r.until(lambda: r.shown[-1] != loading and any(r.shown[-1]))
    r.controls.push("select")
    r.controls.push("move", 2)
    r.controls.push("select")
    r.controls.push("select")
    r.run_for(0.4)
    assert r.core.front is not None, r.runner.log()
    r.controls.push("home")
    r.until(lambda: not r.runner.running(), seconds=1.5)
    assert r.core.menu.notice == ""


GUIDES = [DOCS.parent / "install.md", DOCS.parent / "hardware-test.md", *sorted(DOCS.glob("*.md")), DOCS.parents[1] / "README.md", DOCS.parents[1] / "software/README.md"]


@pytest.mark.parametrize("guide", GUIDES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_link_leads_somewhere(guide):
    links = [link.partition("#")[0] for link in re.findall(r"\]\(([^)\s]+)\)", guide.read_text())]
    assert [link for link in links if link and "://" not in link and not (guide.parent / link).exists()] == []


@pytest.mark.parametrize("guide", GUIDES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_command_in_the_guides_exists(guide, capsys):
    """Also its options. Nothing is run: --help comes first."""
    from shuffy.cli import main
    text = guide.read_text()
    blocks = re.findall(r"^```[a-z]*\n(.*?)^```", text, re.M | re.S)
    written = re.findall(r"`([^`\n]+)`", text) + [line for block in blocks for line in block.splitlines()]
    for line in [found[1] for w in written if (found := re.match(r"(?:sudo )?(?:\.venv/bin/)?shuffy ([a-z].*)", w))]:
        command, *rest = line.split()
        with pytest.raises(SystemExit) as end:
            main([command, "--help"])
        shown = capsys.readouterr().out
        assert end.value.code == 0, line
        assert [w for w in rest if w.startswith("--") and w not in shown] == [], line
