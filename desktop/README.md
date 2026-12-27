# IRIS Desktop

The active native application for real-time camera filters and facial effects.

## Technology stack

| Area | Technologies | Responsibility |
| --- | --- | --- |
| Runtime | Python 3.12+ | Application logic |
| Desktop UI | PySide6 Essentials | Native interface and camera preview |
| 3D glasses overlay | Qt Quick 3D + RuntimeLoader | Live glasses rendering and camera compositing |
| Camera & computer vision | OpenCV | Webcam acquisition, frame conversion and image operations |
| Image processing | NumPy, OpenCV | Array operations and visual effects |
| Face analysis | MediaPipe Face Landmarker | 478 facial landmarks, VIDEO-mode tracking and temporal smoothing |
| Head pose | OpenCV solvePnP | Yaw, pitch and roll from six stable facial landmarks |
| Packaging | PyInstaller | Standalone application builds |
| Testing | pytest | Automated desktop tests |
| Dependency management | uv | Environment and dependency synchronisation |

## Current features

- Native desktop interface built with PySide6.
- Live camera preview powered by OpenCV.
- Real-time image effects: Original, Warm, Cool, Noir, Vivid and Soft Focus.
- Camera pause and restart controls with an FPS display.
- A prominent glasses filter badge integrated into the live-preview header, with a simple Photo / Video capture workflow.
- Local photo capture (JPG) and video recording (MP4) in the user's `Pictures/IRIS` folder, including the rendered glasses overlay preview.
- A local capture confirmation with a preview and direct access to the capture folder.
- Camera frames are processed on the device.
- Real-time face detection with a 478-point facial landmark overlay.
- Temporal EMA smoothing to reduce landmark jitter.
- Face detection runs in the camera thread; the UI only displays its status.
- Live head orientation estimate (yaw, pitch and roll) displayed separately from the camera status.
- Rectangular acetate glasses rendered through Qt Quick 3D and composited over the live camera feed.

## Run from source

Requirements: Python 3.12+ (below 3.15) and [uv](https://docs.astral.sh/uv/).

From the repository root on Ubuntu/Debian:

```bash
cd desktop
uv sync --extra dev
./scripts/install_qt_quick3d_runtime.sh
./run.sh
```

The Qt Quick 3D setup downloads only the matching Ubuntu runtime packages (a few megabytes), extracts them into the user's local data directory, and does not require administrator privileges. The launcher sets the native library, QML module and plugin paths automatically. The `ar3d` extra is intentionally empty: using the 160+ MB PySide6-Addons wheel is unnecessary on this Linux setup.

For a non-AR development session, the regular entry point remains available with `uv run iris`; use `./run.sh` for the Qt Quick 3D glasses renderer.

## Run the tests

```bash
uv run pytest
```

## Build a standalone application

**Linux**
```bash
./build.sh
```

**Windows PowerShell**
```powershell
.\\build.ps1
```

PyInstaller builds for the operating system on which it runs. Run the PowerShell script on Windows to produce a Windows executable.

### Build output

- Linux: `dist/IRIS/IRIS`
- Windows: `dist/IRIS/IRIS.exe`

A Linux bundle has been generated and smoke-tested. Its current size is larger than the target because this development environment uses a system OpenCV build with many optional native libraries. The Windows PowerShell build script must be run on a Windows machine.

## Related documentation

- [Main project README](../README.md)
- [Desktop implementation plan](../docs/requirements/IRIS_DESKTOP_PLAN.md)
- [Development log](../docs/development/DEVELOPMENT_LOG.md)


## Filtre visiteur actif

Le carrousel visiteur expose uniquement le filtre **Lunettes**. Les anciens effets décoratifs (Golden, Cool, Noir, Vivid, Soft focus et Naturel) ne sont plus proposés dans l'interface.


## Visiteur — filtre Lunettes

Le filtre Lunettes 3D est l'unique effet visiteur actif. Son badge illustré est placé dans l'en-tête de l'aperçu en direct ; aucun carrousel vide ou bandeau de filtres n'est affiché sous la caméra.
