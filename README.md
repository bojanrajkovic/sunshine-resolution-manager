# Sunshine Resolution Manager

Intelligent display resolution management for Sunshine game streaming with aspect-ratio-first fallback selection.

## Overview

These Python scripts automatically adjust your display resolution to match streaming clients (like Steam Deck) and restore it when the session ends. The key feature is **intelligent fallback**: when an exact resolution match isn't available, the scripts select the best alternative by matching aspect ratio first, then size.

### Example

- **Client requests:** 1280x800 (16:10 aspect ratio, Steam Deck)
- **Display doesn't support:** 1280x800
- **Script selects:** 1680x1050@60 (16:10 aspect match, score: 77.4)
- **Instead of:** 1920x1080@120 (16:9 aspect, would be wrong choice)

## Features

- **Intelligent Resolution Fallback** - Matches aspect ratio first, then size when exact resolution unavailable
- **Multi-Backend Support** - Works with gnome-randr (GNOME/Wayland) and kscreen-doctor (KDE Plasma/Wayland)
- **Systemd Journal Integration** - Direct logging to systemd journal with graceful fallback
- **State Management** - Automatically saves and restores original resolution
- **Scoring Algorithm** - 50% aspect ratio + 30% size + 20% refresh rate matching

## Requirements

### Python Version
- Python 3.7 or newer (tested with Python 3.14)

### System Requirements
- One of the following display management tools:
  - `gnome-randr` (GNOME on Wayland) - **Recommended**
  - `kscreen-doctor` (KDE Plasma on Wayland)

### Optional Dependencies

**For systemd journal logging:**
```bash
# Fedora/RHEL
sudo dnf install python3-systemd

# Debian/Ubuntu
sudo apt install python3-systemd
```

If `python3-systemd` is not installed, the scripts will fall back to logging to stderr (still functional, just different log destination).

## Installation

### Option 1: Install from GitHub (Recommended)

Using `uvx` (no installation, runs directly):
```bash
uvx --from git+https://github.com/bojanrajkovic/sunshine-resolution-manager sunshine-resolution-do --help
```

Using `uv tool` (persistent installation):
```bash
uv tool install git+https://github.com/bojanrajkovic/sunshine-resolution-manager
```

Using `pipx` (alternative to uv):
```bash
pipx install git+https://github.com/bojanrajkovic/sunshine-resolution-manager
```

### Option 2: Install from Local Directory (Development)

From the project directory:
```bash
# Install in editable mode for development
uv pip install -e .

# Or install normally
uv pip install .
```

### Post-Installation

After installation, the following commands will be available:
- `sunshine-resolution-do` - Sets resolution when streaming starts
- `sunshine-resolution-undo` - Restores original resolution when streaming ends

Update your Sunshine configuration (`~/.config/sunshine/apps.json`) to use the installed commands:
```json
{
  "prep-cmd": [
    {
      "do": "sunshine-resolution-do HDMI-1",
      "undo": "sunshine-resolution-undo"
    }
  ]
}
```

## Usage

These scripts are called automatically by Sunshine. You can also test them manually:

### Test Resolution Change
```bash
export SUNSHINE_CLIENT_WIDTH=1280
export SUNSHINE_CLIENT_HEIGHT=800
export SUNSHINE_CLIENT_FPS=60
export SUNSHINE_APP_NAME="Test App"
export SUNSHINE_APP_ID="test-1"

sunshine-resolution-do HDMI-1
```

### Test Restoration
```bash
export SUNSHINE_APP_NAME="Test App"
export SUNSHINE_APP_ID="test-1"

sunshine-resolution-undo
```

### View Logs
```bash
# Watch logs in real-time
journalctl -t sunshine-resolution -f

# View recent logs
journalctl -t sunshine-resolution --since "5 minutes ago"
```

## How It Works

### Resolution Selection Algorithm

Each available resolution is scored (0-100) based on:

1. **Aspect Ratio Match (50 points):**
   - Exact match: 50 points
   - Similar aspect: Scaled penalty based on difference
   - Example: 16:9 vs 16:10 (~0.078 diff) ≈ 30 points

2. **Size Proximity (30 points):**
   - Prefers resolution >= target
   - Penalizes excessive oversizing
   - Larger resolution than requested: score = 30 × (target_pixels / candidate_pixels)

3. **Refresh Rate (20 points):**
   - Higher FPS preferred
   - Exact match or higher: up to 20 points

The highest-scoring resolution is selected.

### State Management

- Current resolution saved to `/tmp/sunshine-resolution-state.txt`
- Format: `tool|connector|mode_string|timestamp`
- Restored on stream exit
- Cleaned up after successful restoration

## Configuration

### Environment Variables

**Required (set by Sunshine):**
- `SUNSHINE_CLIENT_WIDTH` - Client display width
- `SUNSHINE_CLIENT_HEIGHT` - Client display height
- `SUNSHINE_CLIENT_FPS` - Client refresh rate

**Optional:**
- `SUNSHINE_APP_NAME` - Application name (for logging)
- `SUNSHINE_APP_ID` - Application ID (for logging)
- `DISPLAY_TOOL` - Override tool selection (`gnome-randr` or `kscreen-doctor`)

### Command-Line Arguments

```bash
sunshine-resolution-do [CONNECTOR] [--display-tool TOOL]
```

- `CONNECTOR` - Display connector (e.g., `HDMI-1`, `DP-2`). Auto-detected if not specified.
- `--display-tool` - Override display tool selection (`gnome-randr` or `kscreen-doctor`)

```bash
sunshine-resolution-undo
```

No arguments required. Restores the saved state from previous `sunshine-resolution-do` execution.

## Troubleshooting

### Check if scripts are working
```bash
journalctl -t sunshine-resolution --since "1 hour ago"
```

### Test manually with verbose output
```bash
SUNSHINE_CLIENT_WIDTH=1920 SUNSHINE_CLIENT_HEIGHT=1080 \
  SUNSHINE_CLIENT_FPS=60 sunshine-resolution-do HDMI-1
```

### Check available resolutions
```bash
gnome-randr query
# or
kscreen-doctor -o
```

### Verify systemd.journal is available
```bash
python3 -c "from systemd import journal; print('Available')"
```


## Architecture

### Backend System
- Abstract `DisplayBackend` interface
- `GnomeRandrBackend` - Parses gnome-randr output
- `KScreenBackend` - Parses kscreen-doctor output
- Auto-detection with manual override

### Data Structures
- `Resolution` - Width, height, refresh rate with aspect ratio property
- `DisplayMode` - Resolution + tool-specific mode string
- `DisplayState` - Persistent state for restoration

### Logging
- Direct systemd journal integration via `systemd.journal`
- Fallback to stderr if journal not available
- Identifier: `sunshine-resolution`

## Development

See [`docs/IMPLEMENTATION.md`](docs/IMPLEMENTATION.md) for detailed implementation documentation including:
- Algorithm design and scoring details
- Backend implementation notes
- Testing procedures
- Example scoring scenarios

### Project Structure

```
sunshine-resolution-manager/
├── src/sunshine_resolution/
│   ├── __init__.py          # Package metadata and exports
│   ├── lib.py               # Core library (backends, scoring, logging)
│   ├── do.py                # Entry point for resolution-do command
│   └── undo.py              # Entry point for resolution-undo command
├── docs/
│   └── IMPLEMENTATION.md    # Detailed implementation plan
├── pyproject.toml           # Package configuration
├── LICENSE                  # MIT License
└── README.md                # This file
```

### Building

```bash
uv build
```

This creates distributable packages in `dist/`.

## License

MIT License - see [LICENSE](LICENSE) file for details.
