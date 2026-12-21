# Box Cricket Mini-DRS (4-Camera Third-Umpire Review System)

An offline, Windows desktop **Third-Umpire & No-Ball Review** application built specifically for **box cricket** using **Python, PySide6, and OpenCV**.

Connect **1 to 4 phone cameras at once** (including native 4-camera support for **Iriun Webcam**, USB webcams, Wi-Fi/Hotspot streams, or video files), record every delivery with **`SPACE`**, review frame-by-frame in slow motion with smooth cursor-anchored zoom/pan, calibrate independent no-ball lines per camera, measure ball-pitch contact distance, and call **`LEGAL BALL`** or **`NO BALL`** with instant annotated proof snapshots, trimmed MP4 exports, and a CSV match log.

> **Why manual Third-Umpire review instead of brittle auto-detection?**
> In box cricket, lighting changes, net shadows, and players wearing bright colors cause automatic trackers to miss bounces or give wrong calls. Mini-DRS gives the umpire **100% deterministic control** — crisp instant replay, exact frame stepping, zoomed line overlay, and pixel-distance measurement — completely offline with zero GPU required.

---

## Screenshots

### 1. Live 2×2 Quad View (4 Cameras Connected)
All 4 cameras stream simultaneously with live resolution/FPS HUDs, per-camera status dots, independent calibrated lines, a combined RAM buffer readout, and one-press **`● START REC (SPACE)`** / **`Freeze Buffer`** controls.

![Live 2×2 Quad View](docs/screenshots/01_quad_live_view.png)

### 2. Review Mode — 2×2 Quad View with Decision Banner & Tap Measurement
After stopping a recording with **`SPACE`**, all captured angles stay on screen in Review mode. The selected camera (`CAM 1`, glowing cyan border) shows its calibrated no-ball line, the manual ball-tap crosshair with exact perpendicular distance (`NO BALL (48.0 px)`), the `NO BALL` decision banner, and Trim **In / Out** markers on the timeline scrubber.

![Quad Review Mode with NO BALL Decision](docs/screenshots/02_quad_review_decision.png)

### 3. Dual 2-Camera View, Zoom & Timeline Hover Thumbnail Preview
Switch to **2-Cam** side-by-side mode to compare any two angles (picked via the sidebar `2-Cam` dropdowns). Moving the mouse over the timeline scrubber displays a **floating thumbnail preview** containing the hovered frame, its calibrated line overlay, frame number, and timestamp.

![Dual 2-Camera View with Hover Thumbnail](docs/screenshots/03_dual_view_thumbnail.png)

### 4. Single-Camera Full-Screen Focus & Zoomed `LEGAL BALL` Check
Expand any camera full-screen (`1`, `C1`–`C4`, or `F1`–`F4`), zoom smoothly into the bounce spot (up to **1400%**), right-click where the ball touched the pitch, and press **`L`** (`LEGAL`) or **`N`** (`NO BALL`) to record the decision and export proof.

![Single-Camera Focus Zoomed LEGAL BALL Check](docs/screenshots/04_focus_zoom_review.png)

### 5. 4-Slot Camera Manager (1-Click Iriun Webcam Auto-Assign)
Automatically detects exact Windows camera friendly names (`Iriun Webcam`, `Iriun Webcam #2`, `#3`, `#4`) using `QMediaDevices` without stealing active camera feeds, and lets you mix USB webcams, Wi-Fi/Hotspot streams, and video files in the same session.

![4-Slot Camera Sources Dialog](docs/screenshots/05_sources_dialog.png)

---

## Key Features Explained in Detail

### 1. Multi-Source Camera Capture (Up to 4 Cameras Simultaneously)
Each of the 4 camera slots (`CAM 1`–`CAM 4`) runs in its own background `CaptureWorker` thread and supports three source modes:

- **USB / Virtual Webcams (recommended with Iriun Webcam):**
  - Works seamlessly with **Iriun Webcam** (all 4 virtual devices: `Iriun Webcam`, `Iriun Webcam #2`, `Iriun Webcam #3`, `Iriun Webcam #4`), **DroidCam USB**, **Camo Studio**, USB capture cards, and built-in laptop webcams.
  - Matches cameras by their **exact OS friendly name** instead of raw numeric index alone, so plugging/unplugging devices won't silently swap camera angles.
  - One-click **`Auto-Assign Iriun Cams`** button sorts and maps all detected Iriun cameras into `CAM 1`–`CAM 4` automatically.
- **Wi-Fi / Same Hotspot / RTSP Stream URLs:**
  - Built-in presets for **IP Webcam (Android)** (`http://<ip>:8080/video`), **DroidCam Wi-Fi** (`http://<ip>:4747/video`), and **RTSP** (`rtsp://<ip>:8554/stream`).
  - Displays your laptop's detected LAN/Hotspot IP inside the Sources dialog and remembers up to 8 recent URLs.
  - Automatic reconnection retries every second if a wireless signal momentarily dips.
- **Video File Import:**
  - Open `.mp4`, `.mov`, `.avi`, `.mkv`, `.wmv`, or `.m4v` clips directly into **exact frame-by-frame Review mode** via **Open Video** (ideal for reviewing 120/240 FPS native slow-motion clips from a phone) or assign a video file to any slot in Sources to loop it as a live feed.
- **Shared Camera & Rolling Buffer Controls:**
  - Resolution selector (`1280×720` recommended for 4× Wi-Fi phones, `1920×1080`, `640×480`, or Camera Default), target FPS (`15–240`), buffer duration (`2–20 s`), per-camera RAM cap (`64–1024 MB/cam`), and storage mode (`JPEG` compact default or `Raw` uncompressed BGR).

### 2. Live Grid Layouts: 1, 2 (Any Pair), or 4 Cameras
All enabled cameras stay connected and buffered in the background regardless of which layout is currently displayed:

- **`1` (Single / Focus View):** Full-screen view of the active camera for maximum detail during zoom, calibration, and close calls.
- **`2` (Dual Side-by-Side View):** Compare **any two cameras** side-by-side using the sidebar **`2-Cam: [CAM X] + [CAM Y]`** pickers. Picking a camera already shown on the opposite side cleanly swaps them instead of duplicating the feed. Clicking `C1`–`C4` in Dual mode swaps that camera directly into view.
- **`4` (Quad 2×2 Grid):** Monitor all enabled/recorded cameras together with live status indicator dots:
  - 🟢 **Green:** Live & connected
  - 🔴 **Red:** Actively recording
  - 🟡 **Yellow:** Review clip loaded
  - 🟠 **Orange:** Connecting / reconnecting
  - ⚪ **Gray:** Idle / disconnected
- **Double-Click Interaction:** Double-click any tile in Dual/Quad view to maximize it full-screen; double-click in Single view to reset zoom (or return to Quad view when already at `100%`).
- Layout mode (`layout_mode`) and chosen 2-camera pair (`dual_slots`) are saved automatically in `settings.json`.

### 3. `SPACE` Start/Stop Recording + Rolling RAM Buffer Backup
- **Manual Start/Stop (`SPACE`):**
  - Press **`SPACE`** once in Live mode to begin recording exact frames across **all connected cameras simultaneously** (the top status pill switches to crimson `● REC Xs (NC)` and the button becomes **`■ STOP & REVIEW (SPACE)`**).
  - Recording reuses the exact same encoded frames pushed to the rolling buffer—zero double-encoding CPU overhead.
  - Press **`SPACE`** again to stop recording and jump straight into **Review mode** at frame 1.
  - Press **`Esc`** while recording to cancel cleanly without leaving Live view.
- **Rolling RAM Buffer Backup (`Freeze Buffer`):**
  - Every connected camera continuously maintains a thread-safe circular RAM buffer of the last *N* seconds (bounded by both duration and max MB cap).
  - Forgot to hit Record before a close delivery? Click **`Freeze Buffer`** anytime to snapshot all active rolling buffers straight into Review mode.
  - Even while you are reviewing a delivery, **background capture stays active** so the next ball is never missed.

### 4. Independent Per-Camera Playback, Slow-Mo, Stepping & Trimming
In Review mode, **only the selected camera responds to playback, stepping, scrubbing, and trimming**:

- **Independent `SPACE` Play/Pause:** Press **`SPACE`** to play/pause *only* the highlighted camera (`active_slot`). The other cameras stay completely frozen on their own frames so you can inspect one angle at a time. The top pill displays the active camera (e.g., `PLAYING C1 · 0.25x`).
- **Auto-Pause on Switch:** Clicking another camera (or pressing `C1`–`C4` / `F1`–`F4`) automatically pauses the previous camera right where it stopped, remembers its frame index and Trim In/Out range, and moves the timeline scrubber to the newly selected camera.
- **Exact Frame-by-Frame Stepping:** Use **`←` / `→`** for **±1 exact decoded frame** (auto-pauses playback), or **`Shift+←` / `Shift+→`** for **±5 frames**. Backed by an immutable `ReplayClip` with an LRU decoded-frame cache (`96` frames) so forward/backward stepping is instantaneous and never skips frames.
- **Variable Slow Motion & Loop:** Instant speed buttons (keys **`1`–`5`**): `1x`, `0.5x`, `0.25x`, `0.1x`, `0.05x`. Toggle **`Loop (P)`** to continuously replay the trimmed delivery window.
- **Per-Camera Trim & Cut:** Mark **`In (I)`** and **`Out (O)`** on the selected camera's timeline, jump directly to edges with **`|<`** / **`>|`**, click **`Cut`** to slice that camera's clip to the trimmed region, or **`Reset Trim`** to restore the full range.
- **Timeline Hover Thumbnail Preview:** Moving the mouse anywhere along the scrubber bar pops up a cached thumbnail preview showing the exact frame at the cursor (with that camera's calibrated line overlaid), frame number (`Frame X / Y`), timestamp (`0.200s`), and a dashed vertical guide line.
- **Per-Camera Sync Nudge (`-1f / +1f / 0`):** Stores a per-camera frame offset (`-60` to `+60` frames) in `settings.json` for wireless camera alignment workflows.

### 5. Smooth Cursor-Anchored Zoom & Pan
- **Mouse Wheel Zoom:** Smoothly zooms from **`100%` to `1400%`**, anchored strictly at the image pixel beneath your cursor so the pitch line never jumps away while zooming.
- **Pan:** Left-drag (when zoomed in) or middle-mouse drag anytime to pan across the frame.
- **Reset:** Press **`R`**, click **`100% (R)`** in the top bar, or double-click the canvas.
- Crisp anti-aliased rendering below `3.5×` zoom and sharp nearest-pixel clarity above `3.5×` so ball edges and pitch line contact stay sharp when magnified.

### 6. Independent Per-Camera No-Ball Line Calibration & Removal
Each camera maintains its own completely separate calibration (zero leakage between `CAM 1`, `CAM 2`, `CAM 3`, and `CAM 4`), stored in **normalized `[0..1]` coordinates** so the line stays perfectly aligned even if resolution changes:

- **Calibrate (`C`):** Click **2 points** directly along the painted/taped no-ball line on the pitch. The line extends smoothly across the full frame with a dark backing stroke for contrast, anchor dots, and optional perpendicular alignment ticks.
- **Flip Side (`F`):** Instantly swaps which side counts as **`NO BALL`** (red badge) versus **`LEGAL`** (green badge).
- **Remove Line:** Dedicated **`Remove Line`** buttons in both the top bar and sidebar delete only the selected camera's line from both live/review overlays, hover thumbnails, and `settings.json`.
- **Styling Controls (Sidebar):**
  - Custom **Line Color** picker (with live color swatch icon)
  - **Width** slider (`1–10 px`)
  - **Opacity** slider (`20–100%`)
  - **On-line tolerance** spinbox (`0.0–20.0 px` dead zone classified as `ON LINE`)
  - Toggle **NO BALL / LEGAL side labels**
  - Toggle **subtle translucent red/green side tint**

### 7. Ball Bounce ("Tap") Marker & Pixel-Distance Measurement
- **Right-click** anywhere on a camera (or toggle **`Mark Tap (M)`** and left-click) on the exact spot where the ball first touches the pitch.
- Draws a high-contrast crosshair, a dashed perpendicular drop line directly to the nearest point on the calibrated no-ball line, and a live verdict tag with exact distance in pixels (e.g., `NO BALL (48.0 px)`, `LEGAL (42.0 px)`, or `ON LINE (1.2 px)`).
- Places a small red tick on the timeline scrubber marking the frame where the tap was marked.
- Click **`Clear Tap`** to reset the marker.

### 8. Umpire Decisions, Proof Exports & Match Log
- **One-Key Calls:** Press **`L`** (**`LEGAL BALL`**, green banner) or **`N`** (**`NO BALL`**, red banner), or click the sidebar buttons. Decision banners automatically resize cleanly inside compact Quad tiles as well as Full-Screen view.
- **Audio Feedback:** Optional Windows decision beep cue (distinct ascending tone for `LEGAL BALL`, descending tone for `NO BALL`).
- **Auto-Save Options (Checkboxes in Sidebar):**
  - **Save PNG snapshot on decision** — saves annotated frame (line, tap marker, distance, verdict banner, camera badge, frame label) to `exports/snapshots/`.
  - **Save ALL active camera PNGs** — saves synchronized proof frames from every active camera at once when a call is made.
  - **Save active trimmed MP4 on decision** — exports the active camera's trimmed `In → Out` range in the background to `exports/clips/` (respecting current slow-mo speed factor and optional burned-in line/banner overlay).
- **Manual Exports & Folder Shortcut:**
  - **`Save Snapshot (B)`** — instant PNG freeze-frame save at any moment.
  - **`Export Active Trimmed MP4 (S)`** — background MP4 export (`mp4v`) with progress status updates.
  - **`Open Exports Folder`** — opens `exports/` directly in Windows Explorer.
- **CSV Match Log (`exports/match_log.csv`):** Every decision appends a timestamped row with:
  `timestamp`, `decision`, `source`, `frame_index`, `total_frames`, `clip_time_s`, `bounce_x`, `bounce_y`, `signed_distance_px`, `line_check`, `snapshot_path`, `clip_path`.

---

## Requirements & Installation

- **OS:** Windows 10 / 11 (works best on Python 3.10–3.13)
- **Dependencies** ([requirements.txt](requirements.txt)):
  - `PySide6 >= 6.6` (desktop UI, `QMediaDevices` camera naming, hover thumbnail popups)
  - `opencv-python-headless >= 4.8` (video capture, JPEG/BGR encoding, annotated PNG/MP4 export)
  - `numpy >= 1.24`

```powershell
# Clone the repository
git clone https://github.com/Ashish-chaurasiya/CricketDRSsystem.git
cd CricketDRSsystem

# Install dependencies
py -3.13 -m pip install -r requirements.txt

# Launch the app (or double-click run.bat)
py -3.13 run.py
```

---

## Setting Up 4 Phones with Iriun Webcam

1. Install **Iriun Webcam** on your Windows laptop and on each of your 4 Android/iPhone devices.
2. Connect all phones to the same **5 GHz Wi-Fi router** (or connect via USB cables for lowest lag).
3. **Recommended phone setting:** Set each phone's Iriun resolution to **720p** instead of 1080p/4K so all 4 streams run smoothly with minimal delay.
4. Place **CAM 1** directly to the side of the pitch aligned with the **no-ball line** with steady lighting and locked focus/exposure.
5. Open **Box Cricket Mini-DRS** → click **`Sources`** → click **`Auto-Assign Iriun Cams`** → click **`Connect Enabled Cameras`**.
6. Select **`CAM 1`**, press **`C`**, click 2 points on the pitch no-ball line, and press **`F`** if needed so `NO BALL` is on the bowler side and `LEGAL` is on the batsman side.
7. Press **`SPACE`** to start recording a delivery, **`SPACE`** again to stop and review, **`←` / `→`** to step to the exact bounce frame, right-click to measure, and **`L`** / **`N`** to make the call!

---

## Complete Keyboard Shortcuts Reference

| Shortcut | Mode | Action |
|---|---|---|
| `1` / `2` / `4` buttons | Any | Switch layout: **1** (Single), **2** (Dual side-by-side), **4** (Quad 2×2) |
| `D` | Any | Switch to **Dual (2-Cam)** view |
| `Q` | Any | Switch to **Quad (4-Cam)** view |
| `Tab` | Any | Cycle layout: `1 → 2 → 4` |
| `F1` – `F4` | Any | Focus & select **CAM 1 – CAM 4** (pauses previous playback) |
| `SPACE` | Live | Start recording all enabled cameras / Stop & open Review |
| `SPACE` | Review | Play / Pause **only the selected camera** |
| `←` / `→` | Review | Step selected camera **±1 exact frame** (auto-pauses) |
| `Shift+←` / `Shift+→` | Review | Step selected camera **±5 frames** |
| `1` – `5` | Review | Playback speed: `1x`, `0.5x`, `0.25x`, `0.1x`, `0.05x` |
| `P` | Review | Toggle **Loop playback** |
| `I` / `O` | Review | Set **Trim In / Trim Out** on selected camera |
| `Mouse Wheel` | Any | Smooth cursor-anchored zoom (`100%` – `1400%`) |
| `Left-Drag` / `Mid-Drag` | Any | Pan zoomed video |
| `R` | Any | Reset zoom & pan on selected camera |
| `C` | Any | Calibrate no-ball line (click 2 points on selected camera) |
| `F` | Any | Flip `NO BALL` / `LEGAL` sides on selected camera |
| `M` or `Right-Click` | Any | Mark ball bounce ("tap") spot & measure distance to line |
| `L` | Any | Record **`LEGAL BALL`** call |
| `N` | Any | Record **`NO BALL`** call |
| `B` | Any | Save manual PNG snapshot of selected camera |
| `S` | Review | Export active camera's trimmed MP4 clip |
| `Esc` | Any | Cancel active tool / recording, or return to **Live** view |

---

## Project Structure

```text
CricketDRSsystem/
├── run.py                          # Python application entry point
├── run.bat                         # One-click Windows launcher
├── requirements.txt                # PySide6, OpenCV headless, NumPy
├── settings.json                   # Auto-created local config (gitignored)
├── exports/                        # Auto-created PNGs, MP4s & match_log.csv (gitignored)
├── docs/
│   └── screenshots/                # README screenshots
├── src/
│   └── cricket_drs/
│       ├── __init__.py             # Version & app metadata
│       ├── config.py               # Persistent 4-slot config, per-camera calibrations, line style
│       ├── geometry.py             # Normalized 2D line math, signed distance & classification
│       ├── buffer.py               # Thread-safe RollingFrameBuffer & LRU-cached ReplayClip
│       ├── capture.py              # Friendly camera enumeration, reconnect & CaptureWorker
│       ├── export.py               # Annotated PNG snapshot, MP4 clip writer, CSV log & beep cue
│       └── ui/
│           ├── theme.py            # Dark broadcast-room Qt stylesheet (QSS)
│           ├── canvas.py           # Zoom/pan VideoCanvas, line overlay, tap crosshair & banners
│           ├── timeline.py         # Frame-accurate scrubber with hover thumbnail preview popup
│           ├── source_dialog.py    # 4-slot Sources manager with Auto-Assign Iriun Cams
│           └── main_window.py      # MainWindow orchestrating 1/2/4 grid, capture & review
└── tests/
    ├── test_buffer.py              # Rolling buffer eviction, immutability, slicing & MP4 loading
    ├── test_export.py              # PNG, MP4 & CSV export roundtrip checks
    ├── test_features.py            # 4-cam config isolation, Iriun auto-assign, layouts & per-cam play
    └── test_geometry.py            # Line classification, side flip, scaling & intersection math
```

---

## Running the Test Suite

```powershell
py -3.13 -m unittest discover -s tests -v
```

---

## Troubleshooting & Tips

- **4 Wi-Fi phones feel laggy or drop frames:** Lower each phone's resolution to **720p** inside Iriun Webcam and use a dedicated **5 GHz Wi-Fi router** instead of a single mobile hotspot. Keep buffer mode set to **`JPEG`**.
- **Line calibration disappeared after switching source:** Calibrations are saved per camera name/URL/filename so different angles never overwrite each other. Simply calibrate once per camera angle; it reloads automatically every time you reopen the app.
- **No cameras show up when clicking `Auto-Assign Iriun Cams`:** Make sure **Iriun Webcam** is installed and running on Windows, then click **`Rescan`** inside the Sources dialog.
- **Blur on very fast deliveries:** Place the phone closer to the side of the pitch under bright, even floodlights and lock focus/exposure in your phone camera app. For critical matches, you can also import **120/240 FPS** slow-motion clips recorded directly on your phone using **`Open Video`**.
