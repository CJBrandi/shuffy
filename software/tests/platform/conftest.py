import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def rig(tmp_path):
    from helpers import Rig
    made = []

    def make(*apps, **options):
        made.append(Rig(tmp_path, *apps, **options))
        return made[-1]

    yield make
    for r in made:
        r.finish()


@pytest.fixture
def web():
    from helpers import Web
    w = Web()
    yield w
    w.close()


@pytest.fixture(autouse=True)
def nobody_asks_github(monkeypatch):
    """Port 9 answers nobody. A test that wants an answer brings its own."""
    from shuffy.services import system
    monkeypatch.setattr(system, "RELEASES", "http://127.0.0.1:9/latest")
