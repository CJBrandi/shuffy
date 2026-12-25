"""Every complete example in the guide is run as an app."""

import re
from pathlib import Path

import pytest
from helpers import write_app

DOCS = Path(__file__).resolve().parents[3] / "docs" / "apps"
EXAMPLES = [(f"{file.name} {i}", code) for file in sorted(DOCS.glob("*.md"))
            for i, code in enumerate(re.findall(r"```python\n(.*?)```", file.read_text(), re.S))]


def test_examples_were_found():
    assert len(EXAMPLES) == 7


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
