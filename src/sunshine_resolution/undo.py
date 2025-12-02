"""
Sunshine Resolution "Undo" Command

Restores original display resolution after streaming session ends.
"""

import argparse
import os
import sys

from .lib import (
    DisplayError,
    ToolNotFoundError,
    detect_display_tool,
    SystemdLogger,
    StateManager,
)


def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Restore original display resolution after Sunshine streaming"
    )
    return parser.parse_args()


def main() -> int:
    """
    Main entry point for resolution-undo script.

    Returns:
        Exit code (0 for success, 1 for failure)
    """
    # Setup logging
    SystemdLogger.setup_logging()

    # Log Sunshine app info
    app_name = os.environ.get('SUNSHINE_APP_NAME', 'unknown')
    app_id = os.environ.get('SUNSHINE_APP_ID', 'unknown')
    SystemdLogger.info(f"=== Sunshine App Exit: {app_name} (ID: {app_id}) ===")

    try:
        # Parse arguments
        args = parse_arguments()

        # Load saved state
        state_manager = StateManager()
        state = state_manager.load_state()

        if not state:
            SystemdLogger.warning(
                f"No saved state found at {StateManager.STATE_FILE}"
            )
            SystemdLogger.info("Nothing to restore.")
            return 0

        SystemdLogger.info(
            f"Loaded state: {state.connector} at {state.mode_string} "
            f"(using {state.tool})"
        )

        # Detect display tool (should match saved state)
        try:
            backend = detect_display_tool(state.tool)
            if backend.name != state.tool:
                SystemdLogger.warning(
                    f"Tool mismatch: state says {state.tool}, "
                    f"but detected {backend.name}"
                )
        except ToolNotFoundError as e:
            SystemdLogger.error(str(e))
            return 1

        # Restore original mode
        SystemdLogger.info(
            f"Restoring {state.connector} to {state.mode_string}"
        )

        try:
            success = backend.set_mode(state.connector, state.mode_string)
            if success:
                SystemdLogger.info(
                    f"Resolution restored successfully to {state.mode_string}"
                )
                # Clean up state file on success
                state_manager.clear_state()
                return 0
            else:
                SystemdLogger.error("Failed to restore resolution")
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
