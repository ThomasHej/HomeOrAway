from pathlib import Path

import custom_components

# The test harness ships its own custom_components package; add ours to it.
custom_components.__path__.insert(
    0, str(Path(__file__).parents[1] / "custom_components")
)
