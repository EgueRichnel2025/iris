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
- A large live camera preview with a centered filter strip beneath it.
- Light visual theme; the visitor screen has no header, side panel, capture toolbar or status dashboard.
- Filter choices displayed: Net, Barbe, Lunettes, Chaud, Froid, N&B and Éclat.
- Filter buttons currently provide selection feedback only; effect implementation and wiring are a separate next step.
- Camera frames are processed on the device.
- Real-time face detection with a 478-point facial landmark overlay.
- Temporal EMA smoothing to reduce landmark jitter.
- Face detection runs in the camera thread.
- Rectangular acetate glasses are rendered through Qt Quick 3D when that effect is connected to the visitor interface.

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


## Interface visiteur — première étape

L'écran visiteur est volontairement réduit à deux éléments : l'aperçu caméra en grand et une rangée de filtres centrée en bas, sur un fond clair.

Les choix affichés sont **Net**, **Barbe**, **Lunettes**, **Chaud**, **Froid**, **N&B** et **Éclat**. À cette étape, cliquer sur un filtre change uniquement son état visuel de sélection. Les effets, notamment la barbe, ne sont pas encore implémentés ou reliés aux boutons.
