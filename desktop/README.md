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
- A near full-window live camera preview with compact text-only **Lunettes** and **Moustache + bouc** controls centered beneath it.
- Warm stone background, a muted sage-grey camera surface and a thin copper underline; no filter card, icon or dark theme.
- **Lunettes** is active by default and connected to the live Qt Quick 3D renderer.
- **Moustache + bouc** uses two independent MediaPipe-anchored patches: a soft white moustache above the upper lip and a rounded white goatee on the chin.
- Switching filters updates the active accessory; the 3D glasses path remains separate from the 2D facial-hair compositor.
- The moustache and goatee use separately cached, directionally grown hair strands. Each strand is transformed and rasterized at the final camera resolution so downscaling cannot merge the hairs into a white sticker; the moving mouth remains clipped out.
- Camera frames are processed on the device.
- Real-time face detection with a 478-point facial landmark overlay.
- Temporal EMA smoothing to reduce landmark jitter.
- Face detection runs in the camera thread.
- Rectangular acetate glasses are rendered through Qt Quick 3D over the live camera preview.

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


## Interface visiteur — Lunettes et Moustache + bouc

L'écran visiteur conserve un grand aperçu caméra presque pleine fenêtre et deux contrôles textuels compacts, **Lunettes** et **Moustache + bouc**, centrés juste en dessous. Le filtre 3D Lunettes est actif dès l'ouverture. Le filtre Moustache + bouc compose deux accessoires 2D indépendants : une moustache blanche alignée sur la lèvre supérieure et un bouc blanc arrondi ancré sous la lèvre inférieure jusqu'au menton. Les deux textures de poils sont stables entre les images et suivent les repères faciaux MediaPipe.

La palette reste discrète : fond pierre clair, aperçu gris-sauge et soulignement cuivre sur le filtre sélectionné. Les lunettes 3D restent rendues par Qt Quick 3D ; la moustache et le bouc sont composés dans le thread caméra afin d'être présents dans l'aperçu, les photos et les vidéos.
