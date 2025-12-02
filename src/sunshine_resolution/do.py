"""
Sunshine Resolution "Do" Command

Sets display resolution to match client requirements with intelligent fallback.
Matches resolutions by aspect ratio first, then selects closest available size.
"""

import argparse
import os
import sys
import time

from .lib import (
    Resolution,
    DisplayState,
    DisplayError,
    ToolNotFoundError,
    detect_display_tool,
    select_best_mode,
    calculate_resolution_score,
    SystemdLogger,
    StateManager,
)


def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Set display resolution for Sunshine streaming"
    )
    parser.add_argument(
        "connector",
        nargs="?",
        help="Display connector (e.g., HDMI-1). Auto-detect if not specified."
    )
    parser.add_argument(
        "--display-tool",
        choices=["auto", "gnome-randr", "kscreen-doctor"],
        default=None,
        help="Override display tool selection"
    )
    return parser.parse_args()


def get_client_requirements() -> Resolution:
    """
    Get client resolution requirements from Sunshine environment variables.

    Returns:
        Resolution object with client requirements

    Raises:
        EnvironmentError: If required environment variables are missing
    """
    width_str = os.environ.get('SUNSHINE_CLIENT_WIDTH')
    height_str = os.environ.get('SUNSHINE_CLIENT_HEIGHT')
    fps_str = os.environ.get('SUNSHINE_CLIENT_FPS')

    if not width_str or not height_str:
        raise EnvironmentError(
            "SUNSHINE_CLIENT_WIDTH and SUNSHINE_CLIENT_HEIGHT must be set"
        )

    try:
        width = int(width_str)
        height = int(height_str)
        fps = float(fps_str) if fps_str else None
    except ValueError as e:
        raise EnvironmentError(f"Invalid client resolution values: {e}")

    return Resolution(width=width, height=height, refresh_rate=fps)


def main() -> int:
    """
    Main entry point for resolution-do script.

    Returns:
        Exit code (0 for success, 1 for failure)
    """
    # Setup logging
    SystemdLogger.setup_logging()

    # Log Sunshine app info
    app_name = os.environ.get('SUNSHINE_APP_NAME', 'unknown')
    app_id = os.environ.get('SUNSHINE_APP_ID', 'unknown')
    SystemdLogger.info(f"=== Sunshine App Launch: {app_name} (ID: {app_id}) ===")

    try:
        # Parse arguments
        args = parse_arguments()

        # Get display tool override from environment or command line
        tool_override = args.display_tool or os.environ.get('DISPLAY_TOOL', 'auto')

        # Get client requirements
        try:
            client_res = get_client_requirements()
            SystemdLogger.info(f"Client info: {client_res}")
        except EnvironmentError as e:
            SystemdLogger.error(str(e))
            return 1

        # Detect display tool
        try:
            backend = detect_display_tool(tool_override)
            SystemdLogger.info(f"Auto-detected tool: {backend.name}")
        except ToolNotFoundError as e:
            SystemdLogger.error(str(e))
            return 1

        # Get current state and save it
        try:
            connector, current_mode = backend.get_current_state(args.connector)
            SystemdLogger.info(f"Current display: {connector} at {current_mode}")

            # Save state for later restoration
            state = DisplayState(
                tool=backend.name,
                connector=connector,
                mode_string=current_mode,
                timestamp=time.time()
            )
            StateManager().save_state(state)
            SystemdLogger.info(
                f"Saved current configuration: {connector} at {current_mode} "
                f"(using {backend.name})"
            )
        except DisplayError as e:
            SystemdLogger.error(f"Failed to detect current display: {e}")
            return 1

        # Get available modes
        try:
            modes = backend.get_available_modes(connector)
            if not modes:
                SystemdLogger.error(f"No display modes found for {connector}")
                return 1
            SystemdLogger.info(f"Found {len(modes)} available modes for {connector}")
        except DisplayError as e:
            SystemdLogger.error(f"Failed to query display modes: {e}")
            return 1

        # Select best mode
        best_mode = select_best_mode(modes, client_res)
        if not best_mode:
            SystemdLogger.error(
                f"No suitable resolution found for target {client_res}"
            )
            return 1

        # Check if mode is already current
        if best_mode.is_current:
            SystemdLogger.info(
                f"Target mode {best_mode.mode_string} is already active"
            )
            return 0

        # Log selection details
        score = calculate_resolution_score(client_res, best_mode)
        SystemdLogger.info(
            f"Selected mode: {best_mode.mode_string} "
            f"(score: {score:.1f}, aspect: {best_mode.resolution.aspect_ratio}, "
            f"target was {client_res})"
        )

        # Apply the new mode
        try:
            success = backend.set_mode(connector, best_mode.mode_string)
            if success:
                SystemdLogger.info(
                    f"Resolution changed successfully to {best_mode.mode_string}"
                )
                return 0
            else:
                SystemdLogger.error("Failed to change resolution")
                return 1
        except Exception as e:
            SystemdLogger.error(f"Failed to apply resolution: {e}")
            return 1

    except Exception as e:
        SystemdLogger.error(f"Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
