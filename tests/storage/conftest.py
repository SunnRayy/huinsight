import pytest

from src.storage import gcs


@pytest.fixture(autouse=True)
def _no_tracked_generation():
    """gcs.py tracks the DB generation per process; a test must not inherit another test's baseline."""
    gcs.set_known_generation(None)
    yield
    gcs.set_known_generation(None)
