# Implementation Plan: Python Rewrite of Sunshine Resolution Scripts

## Overview

Rewrite the Sunshine resolution management scripts from bash to Python with intelligent resolution fallback. The key enhancement is matching resolutions by aspect ratio first, then selecting the closest available resolution when an exact match isn't available.

**Problem:** Steam Deck client requests 1280x800 resolution, but HDMI adapter doesn't support it. Current scripts fail instead of finding a suitable fallback.

**Solution:** Python implementation with aspect-ratio-first resolution matching algorithm.

## User Requirements

1. **Resolution selection:** Match aspect ratio first, then choose closest size
   - Example: 1280x800 (16:10) should prefer 1680x1050 (16:10) over 1920x1080 (16:9)
2. **Implementation:** Rewrite in Python for better capability and maintainability
3. **Refresh rate:** Always select highest available refresh rate for chosen resolution

## Architecture

### File Structure

Python implementation organized in project directory:

```
/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/
├── sunshine_resolution_lib.py      # Shared library (~500-600 lines)
├── sunshine-resolution-do.py       # Main script (~150-200 lines)
├── sunshine-resolution-undo.py     # Restoration script (~80-100 lines)
└── PLAN.md                         # Copy of implementation plan
```

### Core Components

**Data Classes:**
- `Resolution`: Width, height, refresh rate with aspect_ratio property (using Fraction)
- `DisplayMode`: Resolution + tool-specific mode string + metadata
- `DisplayState`: Tool, connector, mode string, timestamp for state persistence

**Backend System:**
- `DisplayBackend`: Abstract base class defining interface
- `GnomeRandrBackend`: Implementation for gnome-randr
- `KScreenBackend`: Implementation for kscreen-doctor
- Auto-detection with DISPLAY_TOOL environment variable override

**Supporting Classes:**
- `SystemdLogger`: Wrapper for systemd-cat integration (re-exec pattern)
- `StateManager`: Handle state file persistence at /tmp/sunshine-resolution-state.txt

## Resolution Selection Algorithm

### Scoring System

Each candidate resolution receives a score (0-100) based on three factors:

1. **Aspect Ratio Match (50 points max):**
   - Exact match: 50 points
   - Close match: Scaled penalty based on difference
   - Example: 16:9 vs 16:10 (~0.078 diff) = ~30 points
   - Example: 16:9 vs 4:3 (~0.444 diff) = ~5 points

2. **Size Proximity (30 points max):**
   - Prefer resolution >= target, penalize excessive overshooting
   - Resolution >= target: score = 30 × (target_pixels / candidate_pixels)
   - Resolution < target: score = 15 × (candidate_pixels / target_pixels)

3. **Refresh Rate Match (20 points max):**
   - Higher or equal FPS preferred
   - candidate_fps >= target_fps: score = 20 × (target_fps / candidate_fps)
   - candidate_fps < target_fps: score = 10 × (candidate_fps / target_fps)

### Algorithm Implementation

```python
def select_best_mode(available_modes: List[DisplayMode],
                     target: Resolution) -> Optional[DisplayMode]:
    """
    Select best matching display mode using aspect-ratio-first scoring.

    Returns highest-scoring mode, or None if no suitable modes found.
    """
    if not available_modes:
        return None

    # Calculate scores for all modes
    scored_modes = [
        (mode, calculate_resolution_score(target, mode))
        for mode in available_modes
    ]

    # Sort by score (descending), then by refresh rate (descending)
    scored_modes.sort(key=lambda x: (x[1], x[0].resolution.refresh_rate or 0),
                      reverse=True)

    return scored_modes[0][0]
```

### Example: Steam Deck 1280x800 → 1680x1050

**Target:** 1280x800@60 (16:10 aspect ratio)

**Available modes scores:**
- **1680x1050@60**: Aspect 50 + Size 21.3 + FPS 20 = **91.3 ★ WINNER**
  - Exact 16:10 match, reasonable size increase, exact FPS match
- 1920x1080@120: Aspect 28.9 + Size 19.8 + FPS 10 = 58.7
  - Different aspect (16:9), larger, high FPS less critical
- 1360x765@60: Aspect 28.9 + Size 29.8 + FPS 20 = 78.7
  - Different aspect, but very close in size

## Backend Implementation

### GnomeRandr Backend

**Parsing approach:**
```python
def parse_gnome_randr_output(output: str) -> List[DisplayMode]:
    """
    Parse format:
    HDMI-1 CLB fitHeadlessGS 0x499602db
              1920x1080@119.982    1920x1080   119.98*+  [x1.00+, ...]

    Mode string: "1920x1080@119.982"
    * = current mode, + = preferred mode
    """
    # Use regex to extract mode strings and metadata
    # Create DisplayMode objects with Resolution dataclass
```

**Commands:**
- Query: `gnome-randr query`
- Set mode: `gnome-randr modify HDMI-1 --mode "1920x1080@119.982"`
- Detect primary: Parse "primary: yes" from query output

### KScreen Backend

**Parsing approach:**
```python
def parse_kscreen_output(output: str) -> List[DisplayMode]:
    """
    Parse format:
    Output: HDMI-1
         1: 1920x1080@60
         2: 1680x1050@60
         3: 1920x1080@120*

    Mode string: "1920x1080@120"
    * = current mode
    """
    # Similar regex-based parsing
```

**Commands:**
- Query: `kscreen-doctor -o`
- Set mode: `kscreen-doctor "output.HDMI-1.mode.1920x1080@120"`
- Detect primary: First enabled output

## Logging Integration

**Strategy:** Re-exec pattern (maintains bash compatibility)

```python
# Check if already logging
if not os.environ.get('SUNSHINE_LOGGING'):
    os.environ['SUNSHINE_LOGGING'] = '1'
    os.execvp('systemd-cat', [
        'systemd-cat', '-t', 'sunshine-resolution', '-p', 'info',
        sys.executable, __file__, *sys.argv[1:]
    ])
```

**Fallback:** If systemd-cat not available, output to stderr

**Log content:**
- App launch/exit with SUNSHINE_APP_NAME and SUNSHINE_APP_ID
- Tool detection
- Display detection
- Client info (resolution and FPS)
- Resolution selection with score and reasoning
- Success/failure status

## State Management

**Format:** Pipe-delimited text file (compatible with bash scripts)
```
tool|connector|mode_string|timestamp
gnome-randr|HDMI-1|1920x1080@119.982|1733097845.123
```

**Location:** `/tmp/sunshine-resolution-state.txt`

**Operations:**
- Save on successful detection (before mode change)
- Load and restore in undo script
- Clean up on successful restoration
- Validate format on load, handle corruption gracefully

## Error Handling

**Strategy:** Fail gracefully with clear logging

**Error categories:**
1. **Environment errors:** Missing SUNSHINE_CLIENT_WIDTH/HEIGHT → exit 1, log error
2. **Tool detection errors:** No gnome-randr or kscreen-doctor → exit 1, log error
3. **Display detection errors:** Cannot detect current display → exit 1, no state save
4. **Resolution selection errors:** No suitable resolution → exit 1, keep current resolution
5. **Backend execution errors:** Command fails → exit 1, log error with exit code
6. **State file errors:** Cannot read/write → log warning, continue (non-fatal for "do")

## Features to Preserve

All existing functionality maintained:
- Auto-detect display tool (gnome-randr or kscreen-doctor)
- DISPLAY_TOOL environment variable override
- Display connector override as first argument
- Auto-detect primary display if not specified
- Log to systemd journal with identifier "sunshine-resolution"
- Log Sunshine app info (SUNSHINE_APP_NAME, SUNSHINE_APP_ID)
- Log client info (SUNSHINE_CLIENT_WIDTH, SUNSHINE_CLIENT_HEIGHT, SUNSHINE_CLIENT_FPS)
- State persistence for restoration

## Deployment Strategy

**Project directory approach:**

1. Create project directory and implement Python scripts:
   ```bash
   mkdir -p /var/home/brajkovic/Sync/Working/projects/sunshine-scripts
   # Implement Python scripts in this directory
   ```

2. Update Sunshine configuration to reference new Python scripts:
   - Edit `/var/home/brajkovic/.config/sunshine/apps.json`
   - Update all `prep-cmd` entries:
     ```
     OLD: "/var/home/brajkovic/Sync/Working/sunshine-resolution-do.sh"
     NEW: "/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/sunshine-resolution-do.py"
     ```
   - Update all `detached-cmd` entries:
     ```
     OLD: "/var/home/brajkovic/Sync/Working/sunshine-resolution-undo.sh"
     NEW: "/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/sunshine-resolution-undo.py"
     ```

3. Keep original bash scripts in place as backup:
   ```bash
   # Original scripts remain at:
   # /var/home/brajkovic/Sync/Working/sunshine-resolution-do.sh
   # /var/home/brajkovic/Sync/Working/sunshine-resolution-undo.sh
   ```

**Rollback procedure:**
```bash
# Edit apps.json to revert paths back to original .sh scripts
# Python scripts remain in projects/sunshine-scripts for future use
```

## Dependencies

**Python version:** 3.7+ (system has 3.14 ✓)

**Standard library:**
- `os`, `sys`, `subprocess`, `re`, `argparse`
- `dataclasses`, `fractions`, `time`, `pathlib`
- `typing`, `abc`

**Optional Python package:**
- `python3-systemd` (Fedora/RHEL) or `python3-systemd` (Debian/Ubuntu)
  - Provides: `systemd.journal` module for direct journal logging
  - **Fallback:** If not available, logs to stderr instead
  - Install on Fedora: `sudo dnf install python3-systemd`
  - Install on Ubuntu: `sudo apt install python3-systemd`

**System tools:**
- gnome-randr (available ✓) or kscreen-doctor

## Implementation Steps

### Phase 1: Core Library
1. Create `sunshine_resolution_lib.py` with:
   - Resolution, DisplayMode, DisplayState dataclasses
   - calculate_resolution_score() function with scoring algorithm
   - select_best_mode() function
   - SystemdLogger class with re-exec pattern
   - StateManager class

### Phase 2: Backend System
2. Implement DisplayBackend ABC
3. Implement GnomeRandrBackend with parsing and commands
4. Implement KScreenBackend with parsing and commands
5. Implement detect_display_tool() function

### Phase 3: Main Scripts
6. Create sunshine-resolution-do.py:
   - Argument parsing (connector override)
   - Environment variable reading
   - Main logic: detect → query → select → save state → apply
   - Comprehensive logging

7. Create sunshine-resolution-undo.py:
   - Load state file
   - Restore original resolution
   - Clean up state on success

### Phase 4: Testing
8. Unit tests for scoring algorithm with various scenarios
9. Integration test: full do/undo cycle
10. Manual testing:
    - Test with gnome-randr on HDMI-1
    - Verify 1280x800 → 1680x1050 fallback
    - Check journal logs
    - Test with Sunshine app launch

### Phase 5: Deployment
11. Create project directory structure
12. Copy implementation plan to project directory
13. Set executable permissions on Python scripts
14. Update apps.json to reference new Python script paths (all 11 game entries)
15. Keep original bash scripts as backup
16. Test with one Sunshine app
17. Monitor journal logs for issues

## Critical Files

**Files to create:**
1. `/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/sunshine_resolution_lib.py` - Core library
2. `/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/sunshine-resolution-do.py` - Main script
3. `/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/sunshine-resolution-undo.py` - Restoration script
4. `/var/home/brajkovic/Sync/Working/projects/sunshine-scripts/PLAN.md` - Copy of this plan

**Files to read as reference:**
1. `/var/home/brajkovic/Sync/Working/sunshine-resolution-do.sh` - Current implementation
2. `/var/home/brajkovic/Sync/Working/sunshine-resolution-undo.sh` - Current restoration logic

**Configuration file to update:**
- `/var/home/brajkovic/.config/sunshine/apps.json` - Update all prep-cmd and detached-cmd paths to point to new .py scripts

## Success Criteria

1. ✓ Steam Deck 1280x800 client selects 1680x1050 fallback (not 1920x1080)
2. ✓ All existing functionality preserved
3. ✓ Drop-in replacement for bash scripts
4. ✓ Logging to systemd journal works correctly
5. ✓ State save/restore cycle works reliably
6. ✓ Graceful error handling with clear messages
7. ✓ No external dependencies required
