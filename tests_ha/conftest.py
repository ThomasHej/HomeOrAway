from pathlib import Path

import custom_components

# The test harness has its own custom_components; point the package at ours too.
custom_components.__path__ = [
    str(Path(__file__).parents[1] / "custom_components"),
    *custom_components.__path__,
]
