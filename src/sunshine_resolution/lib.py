"""
Sunshine Resolution Management Library

Core library for intelligent display resolution selection with aspect-ratio-first
matching algorithm. Supports gnome-randr and kscreen-doctor backends.
"""

import os
import re
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import List, Optional, Tuple


# ============================================================================
# Data Classes
# ============================================================================

@dataclass
class Resolution:
    """Display resolution with width, height, and optional refresh rate."""
    width: int
    height: int
    refresh_rate: Optional[float] = None

    @property
    def aspect_ratio(self) -> Fraction:
        """Return simplified aspect ratio as Fraction (e.g., 16/10, 16/9)."""
        return Fraction(self.width, self.height)

    @property
    def pixel_count(self) -> int:
        """Total pixels for size comparison."""
        return self.width * self.height

    def __str__(self) -> str:
        if self.refresh_rate:
            return f"{self.width}x{self.height}@{self.refresh_rate:.2f}"
        return f"{self.width}x{self.height}"


@dataclass
class DisplayMode:
    """Complete display mode with resolution and tool-specific metadata."""
    resolution: Resolution
    mode_string: str  # Tool-specific mode identifier
    is_current: bool = False
    supports_vrr: bool = False

    def __str__(self) -> str:
        flags = []
        if self.is_current:
            flags.append("current")
        if self.supports_vrr:
            flags.append("vrr")
        flag_str = f" ({', '.join(flags)})" if flags else ""
        return f"{self.mode_string}{flag_str}"


@dataclass
class DisplayState:
    """Persistent state for resolution restoration."""
    tool: str  # "gnome-randr" or "kscreen-doctor"
    connector: str  # e.g., "HDMI-1"
    mode_string: str  # Original mode to restore
    timestamp: float  # When state was saved


# ============================================================================
# Resolution Selection Algorithm
# ============================================================================

def calculate_resolution_score(target: Resolution, candidate: DisplayMode) -> float:
    """
    Calculate match score (0-100) for a candidate resolution.

    Scoring weights:
    - Aspect ratio match: 50 points (exact match) or scaled penalty
    - Size proximity: 30 points (closer is better)
    - Refresh rate match: 20 points

    Args:
        target: Desired resolution from client
        candidate: Available display mode to score

    Returns:
        Score from 0-100, higher is better match
    """
    score = 0.0

    # 1. Aspect Ratio Scoring (50 points max)
    target_ar = float(target.aspect_ratio)
    candidate_ar = float(candidate.resolution.aspect_ratio)

    if abs(target_ar - candidate_ar) < 0.001:  # Exact match (float comparison)
        score += 50.0
    else:
        # Penalize aspect ratio difference
        ar_diff = abs(target_ar - candidate_ar)
        # 16:9 vs 16:10 diff ≈ 0.078, should score ~30 points
        # 16:9 vs 4:3 diff ≈ 0.444, should score ~5 points
        aspect_score = max(0, 50 - (ar_diff * 100))
        score += aspect_score

    # 2. Size Proximity (30 points max)
    target_pixels = target.pixel_count
    candidate_pixels = candidate.resolution.pixel_count

    if candidate_pixels >= target_pixels:
        # Good: resolution >= target
        size_ratio = target_pixels / candidate_pixels
        # Exact size = 1.0 (30 pts), 2x larger = 0.5 (15 pts)
        size_score = 30 * size_ratio
    else:
        # Acceptable but less preferred: smaller than requested
        size_ratio = candidate_pixels / target_pixels
        # Penalize more heavily for being too small
        size_score = 15 * size_ratio

    score += size_score

    # 3. Refresh Rate Match (20 points max)
    if target.refresh_rate and candidate.resolution.refresh_rate:
        target_fps = target.refresh_rate
        candidate_fps = candidate.resolution.refresh_rate

        if candidate_fps >= target_fps:
            # Higher or equal refresh rate is good
            fps_ratio = min(target_fps / candidate_fps, 1.0)
            score += 20 * fps_ratio
        else:
            # Lower refresh rate is less desirable
            fps_ratio = candidate_fps / target_fps
            score += 10 * fps_ratio
    elif candidate.resolution.refresh_rate:
        # Target has no FPS preference, award points for any FPS
        score += 10

    return score


def select_best_mode(available_modes: List[DisplayMode],
                     target: Resolution) -> Optional[DisplayMode]:
    """
    Select best matching display mode using aspect-ratio-first scoring.

    Args:
        available_modes: List of available display modes
        target: Desired resolution from client

    Returns:
        Best matching DisplayMode, or None if no suitable modes found
    """
    if not available_modes:
        return None

    # Calculate scores for all modes
    scored_modes = [
        (mode, calculate_resolution_score(target, mode))
        for mode in available_modes
    ]

    # Sort by score (descending), then by refresh rate (descending) as tiebreaker
    scored_modes.sort(
        key=lambda x: (x[1], x[0].resolution.refresh_rate or 0),
        reverse=True
    )

    return scored_modes[0][0]


# ============================================================================
# Display Backend System
# ============================================================================

class DisplayError(Exception):
    """Base exception for display-related errors."""
    pass


class ToolNotFoundError(DisplayError):
    """Raised when display management tool is not found."""
    pass


class DisplayBackend(ABC):
    """Abstract base class for display management tools."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Backend name (e.g., 'gnome-randr')."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if this tool is installed and executable."""
        pass

    @abstractmethod
    def get_available_modes(self, connector: str) -> List[DisplayMode]:
        """
        Query available display modes for connector.

        Args:
            connector: Display connector name (e.g., "HDMI-1")

        Returns:
            List of available DisplayMode objects

        Raises:
            DisplayError: If query fails
        """
        pass

    @abstractmethod
    def get_current_state(self, connector: Optional[str]) -> Tuple[str, str]:
        """
        Get current connector and mode string.

        Args:
            connector: Optional connector name, auto-detect if None

        Returns:
            Tuple of (connector, mode_string)

        Raises:
            DisplayError: If detection fails
        """
        pass

    @abstractmethod
    def set_mode(self, connector: str, mode_string: str) -> bool:
        """
        Apply a display mode.

        Args:
            connector: Display connector name
            mode_string: Tool-specific mode identifier

        Returns:
            True if successful, False otherwise
        """
        pass

    @abstractmethod
    def detect_primary_connector(self) -> str:
        """
        Auto-detect primary display connector.

        Returns:
            Connector name (e.g., "HDMI-1")

        Raises:
            DisplayError: If detection fails
        """
        pass


class GnomeRandrBackend(DisplayBackend):
    """Backend for gnome-randr display management tool."""

    @property
    def name(self) -> str:
        return "gnome-randr"

    def is_available(self) -> bool:
        """Check if gnome-randr is installed."""
        try:
            subprocess.run(
                ["gnome-randr", "--version"],
                capture_output=True,
                check=False,
                timeout=5
            )
            return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def _run_query(self) -> str:
        """Run gnome-randr query and return output."""
        try:
            result = subprocess.run(
                ["gnome-randr", "query"],
                capture_output=True,
                text=True,
                check=True,
                timeout=10
            )
            return result.stdout
        except subprocess.CalledProcessError as e:
            raise DisplayError(f"gnome-randr query failed: {e.stderr}")
        except subprocess.TimeoutExpired:
            raise DisplayError("gnome-randr query timed out")

    def get_available_modes(self, connector: str) -> List[DisplayMode]:
        """Parse gnome-randr output for available modes."""
        output = self._run_query()
        modes = []

        current_connector = None
        for line in output.split('\n'):
            # Detect connector line (no leading whitespace)
            if not line.startswith(' ') and line.strip() and ' ' in line:
                parts = line.split()
                if parts:
                    current_connector = parts[0]
                continue

            # Parse mode line (starts with whitespace)
            if line.startswith(' ') and current_connector == connector:
                # Match mode format: "1920x1080@119.982"
                match = re.match(r'\s+(\d+x\d+@[\d.]+)', line)
                if match:
                    mode_str = match.group(1)
                    is_current = '*' in line
                    supports_vrr = '+vrr' in line

                    # Parse resolution components
                    res_match = re.match(r'(\d+)x(\d+)@([\d.]+)', mode_str)
                    if res_match:
                        resolution = Resolution(
                            width=int(res_match.group(1)),
                            height=int(res_match.group(2)),
                            refresh_rate=float(res_match.group(3))
                        )
                        modes.append(DisplayMode(
                            resolution=resolution,
                            mode_string=mode_str,
                            is_current=is_current,
                            supports_vrr=supports_vrr
                        ))

        return modes

    def get_current_state(self, connector: Optional[str]) -> Tuple[str, str]:
        """Get current connector and mode."""
        output = self._run_query()

        # Auto-detect connector if not specified
        if not connector:
            connector = self.detect_primary_connector()

        # Find current mode for connector
        current_connector = None
        for line in output.split('\n'):
            if not line.startswith(' ') and line.strip() and ' ' in line:
                parts = line.split()
                if parts:
                    current_connector = parts[0]
                continue

            if line.startswith(' ') and current_connector == connector:
                if '*' in line:
                    # Current mode marked with *
                    match = re.match(r'\s+(\d+x\d+@[\d.]+)', line)
                    if match:
                        return connector, match.group(1)

        raise DisplayError(f"Could not find current mode for {connector}")

    def set_mode(self, connector: str, mode_string: str) -> bool:
        """Set display mode using gnome-randr modify."""
        try:
            result = subprocess.run(
                ["gnome-randr", "modify", connector, "--mode", mode_string],
                capture_output=True,
                text=True,
                check=True,
                timeout=10
            )
            return result.returncode == 0
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print(f"Failed to set mode: {e}", file=sys.stderr)
            return False

    def detect_primary_connector(self) -> str:
        """Detect primary display connector."""
        output = self._run_query()

        # Look for "primary: yes" marker
        lines = output.split('\n')
        for i, line in enumerate(lines):
            if 'primary: yes' in line:
                # Look backwards for the connector
                for j in range(i - 1, max(0, i - 10), -1):
                    if 'associated physical monitors:' in lines[j]:
                        # Next line should have the connector
                        if j + 1 < len(lines):
                            parts = lines[j + 1].split()
                            if parts:
                                return parts[0]

        raise DisplayError("Could not detect primary connector")


class KScreenBackend(DisplayBackend):
    """Backend for kscreen-doctor display management tool."""

    @property
    def name(self) -> str:
        return "kscreen-doctor"

    def is_available(self) -> bool:
        """Check if kscreen-doctor is installed."""
        try:
            subprocess.run(
                ["kscreen-doctor", "--help"],
                capture_output=True,
                check=False,
                timeout=5
            )
            return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    def _run_query(self) -> str:
        """Run kscreen-doctor query and return output."""
        try:
            result = subprocess.run(
                ["kscreen-doctor", "-o"],
                capture_output=True,
                text=True,
                check=True,
                timeout=10
            )
            return result.stdout
        except subprocess.CalledProcessError as e:
            raise DisplayError(f"kscreen-doctor query failed: {e.stderr}")
        except subprocess.TimeoutExpired:
            raise DisplayError("kscreen-doctor query timed out")

    def get_available_modes(self, connector: str) -> List[DisplayMode]:
        """Parse kscreen-doctor output for available modes."""
        output = self._run_query()
        modes = []

        in_connector_section = False
        for line in output.split('\n'):
            # Detect connector section
            if line.startswith('Output:'):
                parts = line.split()
                if len(parts) >= 2:
                    in_connector_section = (parts[1] == connector)
                continue

            # Parse mode lines in connector section
            if in_connector_section and ':' in line:
                # Match format: "  1: 1920x1080@60" or "  3: 1920x1080@120*"
                match = re.match(r'\s+\d+:\s*(\d+x\d+@[\d.]+)(\*)?', line)
                if match:
                    mode_str = match.group(1)
                    is_current = match.group(2) == '*'

                    # Parse resolution components
                    res_match = re.match(r'(\d+)x(\d+)@([\d.]+)', mode_str)
                    if res_match:
                        resolution = Resolution(
                            width=int(res_match.group(1)),
                            height=int(res_match.group(2)),
                            refresh_rate=float(res_match.group(3))
                        )
                        modes.append(DisplayMode(
                            resolution=resolution,
                            mode_string=mode_str,
                            is_current=is_current,
                            supports_vrr=False
                        ))

        return modes

    def get_current_state(self, connector: Optional[str]) -> Tuple[str, str]:
        """Get current connector and mode."""
        output = self._run_query()

        # Auto-detect connector if not specified
        if not connector:
            connector = self.detect_primary_connector()

        # Find current mode for connector
        in_connector_section = False
        for line in output.split('\n'):
            if line.startswith('Output:'):
                parts = line.split()
                if len(parts) >= 2:
                    in_connector_section = (parts[1] == connector)
                continue

            if in_connector_section and '*' in line:
                # Current mode marked with *
                match = re.match(r'\s+\d+:\s*(\d+x\d+@[\d.]+)\*', line)
                if match:
                    return connector, match.group(1)

        raise DisplayError(f"Could not find current mode for {connector}")

    def set_mode(self, connector: str, mode_string: str) -> bool:
        """Set display mode using kscreen-doctor."""
        try:
            command_str = f"output.{connector}.mode.{mode_string}"
            result = subprocess.run(
                ["kscreen-doctor", command_str],
                capture_output=True,
                text=True,
                check=True,
                timeout=10
            )
            return result.returncode == 0
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            print(f"Failed to set mode: {e}", file=sys.stderr)
            return False

    def detect_primary_connector(self) -> str:
        """Detect primary (first enabled) connector."""
        output = self._run_query()

        # Look for first enabled output
        for line in output.split('\n'):
            if line.startswith('Output:'):
                parts = line.split()
                if len(parts) >= 2:
                    return parts[1]

        raise DisplayError("Could not detect any connector")


def detect_display_tool(tool_override: Optional[str] = None) -> DisplayBackend:
    """
    Detect and return appropriate display backend.

    Args:
        tool_override: Optional tool name override from environment

    Returns:
        Appropriate DisplayBackend instance

    Raises:
        ToolNotFoundError: If no supported tool is available
    """
    if tool_override and tool_override != "auto":
        if tool_override == "gnome-randr":
            backend = GnomeRandrBackend()
            if backend.is_available():
                return backend
            raise ToolNotFoundError(f"gnome-randr not found (override specified)")
        elif tool_override == "kscreen-doctor":
            backend = KScreenBackend()
            if backend.is_available():
                return backend
            raise ToolNotFoundError(f"kscreen-doctor not found (override specified)")
        else:
            raise ToolNotFoundError(f"Unknown tool: {tool_override}")

    # Auto-detect
    gnome_backend = GnomeRandrBackend()
    if gnome_backend.is_available():
        return gnome_backend

    kscreen_backend = KScreenBackend()
    if kscreen_backend.is_available():
        return kscreen_backend

    raise ToolNotFoundError("Neither gnome-randr nor kscreen-doctor found")


# ============================================================================
# Logging Integration
# ============================================================================

class SystemdLogger:
    """Logger that integrates with systemd journal directly."""

    _use_journal = None
    _journal = None

    @classmethod
    def _init_journal(cls) -> None:
        """Initialize journal logging (lazy initialization)."""
        if cls._use_journal is not None:
            return

        try:
            from systemd import journal
            cls._journal = journal
            cls._use_journal = True
        except ImportError:
            cls._use_journal = False
            print("INFO: systemd.journal not available, logging to stderr",
                  file=sys.stderr)

    @staticmethod
    def setup_logging() -> None:
        """
        Setup logging (no-op for direct journal logging).
        Kept for API compatibility.
        """
        SystemdLogger._init_journal()

    @classmethod
    def info(cls, message: str) -> None:
        """Log info message."""
        cls._init_journal()
        if cls._use_journal:
            cls._journal.send(
                message,
                PRIORITY=cls._journal.LOG_INFO,
                SYSLOG_IDENTIFIER="sunshine-resolution"
            )
        else:
            print(f"INFO: {message}")

    @classmethod
    def error(cls, message: str) -> None:
        """Log error message."""
        cls._init_journal()
        if cls._use_journal:
            cls._journal.send(
                message,
                PRIORITY=cls._journal.LOG_ERR,
                SYSLOG_IDENTIFIER="sunshine-resolution"
            )
        else:
            print(f"ERROR: {message}", file=sys.stderr)

    @classmethod
    def warning(cls, message: str) -> None:
        """Log warning message."""
        cls._init_journal()
        if cls._use_journal:
            cls._journal.send(
                message,
                PRIORITY=cls._journal.LOG_WARNING,
                SYSLOG_IDENTIFIER="sunshine-resolution"
            )
        else:
            print(f"WARNING: {message}", file=sys.stderr)


# ============================================================================
# State Management
# ============================================================================

class StateManager:
    """Manage persistent state for resolution restoration."""

    STATE_FILE = "/tmp/sunshine-resolution-state.txt"

    def save_state(self, state: DisplayState) -> bool:
        """
        Save display state to file.

        Args:
            state: DisplayState to persist

        Returns:
            True if successful, False otherwise
        """
        try:
            with open(self.STATE_FILE, 'w') as f:
                f.write(f"{state.tool}|{state.connector}|"
                       f"{state.mode_string}|{state.timestamp}\n")
            return True
        except OSError as e:
            SystemdLogger.error(f"Failed to save state: {e}")
            return False

    def load_state(self) -> Optional[DisplayState]:
        """
        Load display state from file.

        Returns:
            DisplayState if file exists and is valid, None otherwise
        """
        try:
            if not Path(self.STATE_FILE).exists():
                return None

            with open(self.STATE_FILE, 'r') as f:
                line = f.read().strip()

            parts = line.split('|')
            if len(parts) >= 3:
                return DisplayState(
                    tool=parts[0],
                    connector=parts[1],
                    mode_string=parts[2],
                    timestamp=float(parts[3]) if len(parts) > 3 else 0.0
                )
        except (OSError, ValueError) as e:
            SystemdLogger.error(f"Failed to load state: {e}")

        return None

    def clear_state(self) -> bool:
        """
        Remove state file.

        Returns:
            True if successful or file doesn't exist, False on error
        """
        try:
            if Path(self.STATE_FILE).exists():
                Path(self.STATE_FILE).unlink()
            return True
        except OSError as e:
            SystemdLogger.error(f"Failed to remove state file: {e}")
            return False
