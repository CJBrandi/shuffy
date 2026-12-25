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
