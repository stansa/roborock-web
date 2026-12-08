"""Isolated python-roborock compatibility helpers.

V2 never edits files inside `.venv`. Library quirks are handled here and
installed at process start via `install()`.
"""

from .clean_modes import complete_water_modes, get_cleaning_mode_options_compat, install

__all__ = [
    "complete_water_modes",
    "get_cleaning_mode_options_compat",
    "install",
]
