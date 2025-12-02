"""
Sunshine Resolution Manager

Intelligent display resolution management for Sunshine game streaming
with aspect-ratio-first fallback selection.
"""

__version__ = "1.0.0"
__author__ = "Bojan Rajkovic"
__license__ = "MIT"

from .lib import (
    Resolution,
    DisplayMode,
    DisplayState,
    DisplayBackend,
    GnomeRandrBackend,
    KScreenBackend,
    detect_display_tool,
    calculate_resolution_score,
    select_best_mode,
    SystemdLogger,
    StateManager,
)

__all__ = [
    "Resolution",
    "DisplayMode",
    "DisplayState",
    "DisplayBackend",
    "GnomeRandrBackend",
    "KScreenBackend",
    "detect_display_tool",
    "calculate_resolution_score",
    "select_best_mode",
    "SystemdLogger",
    "StateManager",
]
