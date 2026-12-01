from pathlib import Path

import pytest


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_text():
    def load(name):
        return (FIXTURES / name).read_text(encoding="utf-8")

    return load
