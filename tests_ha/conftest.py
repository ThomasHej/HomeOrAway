from pathlib import Path

import custom_components
import pytest

# The test harness has its own custom_components; point the package at ours too.
custom_components.__path__ = [
    str(Path(__file__).parents[1] / "custom_components"),
    *custom_components.__path__,
]


@pytest.fixture(autouse=True)
def _recorder(recorder_mock, enable_custom_integrations):
    """A real history database, which has to be set up before hass."""
