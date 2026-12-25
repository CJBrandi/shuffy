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
