# Box Cricket Mini-DRS (4-Camera Quad View)

A lightweight, offline Windows desktop **Third-Umpire / No-Ball Review** app for box cricket. Connect **up to 4 cameras at once** — including all 4 **Iriun Webcam** virtual cameras (`Iriun Webcam`, `#2`, `#3`, `#4`), USB webcams, Wi-Fi/Hotspot streams, or video files — press `SPACE` to start/stop **synced recording**, hover the timeline bar for instant thumbnail previews, switch smoothly between **2×2 Quad View** and **Full-Screen Focus**, zoom/pan, calibrate independent no-ball lines per camera, and export **LEGAL** / **NO BALL** proof snapshots and trimmed slow-mo MP4 clips.

---

## Quick Start

1. **Install dependencies** (if needed):
   ```powershell
   py -3.13 -m pip install -r requirements.txt
   ```
2. **Launch the app** — double-click `run.bat` or run:
   ```powershell
   py -3.13 run.py
   ```

---

## Connecting 4 Iriun Webcams (1-Click Setup)

1. Open **Iriun Webcam** on Windows and connect up to 4 phones (Wi-Fi or USB — **720p** recommended on each phone for smooth low-latency video).
2. In **Mini-DRS**, click **Sources** in the top bar.
3. Click **`Auto-Assign Iriun Cams`** — automatically maps:
   - `CAM 1 · No-Ball Line` → `Iriun Webcam`
   - `CAM 2 · Bowler Crease` → `Iriun Webcam #2`
   - `CAM 3 · Front / Umpire` → `Iriun Webcam #3`
   - `CAM 4 · Wicket / Run-Out` → `Iriun Webcam #4`
4. Click **Connect Enabled Cameras**.

You can also mix any slot between **USB / Webcam (Iriun)**, **Wi-Fi / Hotspot URL** (IP Webcam / DroidCam / RTSP), or **Video File** (`.mp4`, `.mov`, `.avi`, `.mkv`).

---

## Fast Keyboard Shortcuts

| Key | Action |
|---|---|
| `1` / `2` / `4` buttons | Switch grid layout: **1** (Single), **2** (Dual side-by-side — pick any pair), **4** (Quad 2×2) |
| `Tab` | Cycle layout: **1 → 2 → 4** (`D` = 2-Cam, `Q` = 4-Cam) |
| `F1` – `F4` | Focus **CAM 1 – CAM 4** full-screen (or click/double-click any tile) |
| `SPACE` | **Live:** Start recording on all enabled cams → press again to stop & review · **Review:** Play / Pause **ONLY the selected camera** |
| `←` / `→` | Step **selected camera** ±1 exact frame (`Shift` ±5f); other cameras stay paused |
| `Hover Timeline` | Live **thumbnail preview** (with active camera's line overlay) + frame & time |
| `Mouse Wheel` | Smooth cursor-anchored zoom (`100%` – `1400%`) |
| `Drag` (or `Middle Drag`) | Pan zoomed video |
| `R` / Double-Click | Reset zoom & pan (or toggle Quad View when at 100%) |
| `L` / `N` | Record **LEGAL BALL** / **NO BALL** (banner + beep + optional single or all-4 PNGs) |
| `I` / `O` | Set **Trim In / Out** markers (use **Cut** to isolate delivery across synced cams) |
| `1` – `5` | Playback speed: `1x`, `0.5x`, `0.25x`, `0.1x`, `0.05x` |
| `P` | Toggle Loop playback |
| `C` / `F` | Calibrate / Flip **NO BALL** & **LEGAL** sides on selected camera |
| `Remove Line` button | Delete calibrated line on selected camera only (top bar or sidebar) |
| `M` or `Right-Click` | Mark ball tap spot & measure pixel distance to selected camera's line |
| `B` / `S` | Save snapshot (`.png`) / Export active trimmed clip (`.mp4`) |
| `Esc` | Cancel tool / recording, or return to **Live** (rolling buffers stay active!) |

---

## Syncing 4 Wireless Phones

Because Wi-Fi cameras don't share hardware genlock, one phone may lag by 1–3 frames. Every frame is stamped with its laptop arrival timestamp, and you can select any camera and use **`Sync nudge: -1f / +1f`** in the sidebar to lock the exact bounce frame across all 4 angles.

---

## Exports & Saved Settings

- `settings.json` — persists all 4 camera slots, friendly names, sync offsets, recent URLs, independent per-camera line calibrations, and export preferences.
- `exports/snapshots/` — annotated PNG freeze-frames (single or all active cameras).
- `exports/clips/` — trimmed MP4 replay clips from the active camera.
- `exports/match_log.csv` — timestamped match log of every `LEGAL` / `NO BALL` call.

---

## Running Tests

```powershell
py -3.13 -m unittest discover -s tests -v
```
