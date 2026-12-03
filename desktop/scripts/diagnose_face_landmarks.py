"""Interactive webcam diagnostic for IRIS Face Landmarker (no frames are saved)."""
from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np

from iris.vision.camera_calibration import CameraProjectionCalibrator
from iris.vision.face_binding import build_face_binding
from iris.vision.face_landmarker import FaceLandmarker
from iris.vision.head_binding import build_head_binding

PHASES = [
    ("FACE", "Regarde droit vers la camera. Garde la tete droite."),
    ("GAUCHE", "Tourne le nez vers ta GAUCHE. Garde cette position."),
    ("DROITE", "Tourne le nez vers ta DROITE. Garde cette position."),
    ("INCLINAISON G.", "Penche la tete vers ton epaule GAUCHE. Ne tourne pas le nez."),
    ("INCLINAISON D.", "Penche la tete vers ton epaule DROITE. Ne tourne pas le nez."),
    ("RECULE", "Recule un peu ta tete, sans sortir du cadre."),
    ("AVANCE", "Avance un peu ta tete, sans sortir du cadre."),
]
KEY_IDS = {
    "top": 10, "chin": 152, "nose": 1, "bridge": 168,
    "eye_outer_L": 33, "eye_inner_L": 133,
    "eye_inner_R": 362, "eye_outer_R": 263,
    "brow_L": 105, "brow_R": 334,
    "temple_L": 127, "temple_R": 356,
    "cheek_L": 234, "cheek_R": 454,
}
EYE_IDS = (33, 133, 362, 263)


def summarize_phase(samples: list[dict], width: int, height: int) -> dict:
    total = len(samples)
    detected = [s for s in samples if s["detected"]]
    output = {
        "frames": total,
        "faces_detected": len(detected),
        "detection_rate": len(detected) / total if total else 0.0,
        "matrix_rate": (
            sum(s["matrix"] for s in detected) / len(detected) if detected else 0.0
        ),
        "valid_face_transform_rate": (
            sum(s["face_transform"] for s in detected) / len(detected)
            if detected else 0.0
        ),
        "valid_camera_projection_rate": (
            sum(s["projection"] for s in detected) / len(detected)
            if detected else 0.0
        ),
        "head_binding_ready_frames": sum(s["projection"] for s in detected),
        "valid_head_binding_rate": (
            sum(s["head_binding"] for s in detected if s["projection"])
            / sum(s["projection"] for s in detected)
            if any(s["projection"] for s in detected) else 0.0
        ),
        "landmark_count": (
            int(np.median([s["landmark_count"] for s in detected])) if detected else 0
        ),
    }
    eye_spans = []
    normalized_points = []
    face_widths = []
    for item in detected:
        points = item["points"]
        if points.shape[0] <= max(KEY_IDS.values()):
            continue
        eye_mid = np.mean(points[list(EYE_IDS), :2], axis=0)
        eye_span = float(np.linalg.norm(points[362, :2] - points[133, :2]))
        face_width = float(abs(points[356, 0] - points[127, 0]))
        if eye_span <= 1e-5:
            continue
        eye_spans.append(eye_span * width)
        face_widths.append(face_width * width)
        normalized_points.append(
            np.stack([(points[index, :2] - eye_mid) / eye_span
                      for index in KEY_IDS.values()])
        )
    if eye_spans:
        stack = np.stack(normalized_points)
        # Overall spread includes any residual pose changes during the phase.
        spread = np.std(stack, axis=0)
        output["median_relative_landmark_spread_px"] = float(
            np.median(np.sqrt(np.sum(spread**2, axis=1))) * np.median(eye_spans)
        )
        if len(stack) > 1:
            frame_motion = np.sqrt(np.sum(np.diff(stack, axis=0) ** 2, axis=2))
            output["median_frame_to_frame_motion_px"] = float(
                np.median(frame_motion) * np.median(eye_spans)
            )
            output["p95_frame_to_frame_motion_px"] = float(
                np.percentile(frame_motion, 95) * np.median(eye_spans)
            )
        else:
            output["median_frame_to_frame_motion_px"] = None
            output["p95_frame_to_frame_motion_px"] = None
        output["median_eye_distance_px"] = float(np.median(eye_spans))
        output["median_side_face_width_px"] = float(np.median(face_widths))
    else:
        output["median_relative_landmark_spread_px"] = None
        output["median_frame_to_frame_motion_px"] = None
        output["p95_frame_to_frame_motion_px"] = None
        output["median_eye_distance_px"] = None
        output["median_side_face_width_px"] = None
    return output


def main() -> int:
    cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
    if not cap.isOpened():
        raise RuntimeError("Impossible d'ouvrir la webcam /dev/video0.")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    detector = FaceLandmarker(num_faces=1)
    phase_samples: dict[str, list[dict]] = {name: [] for name, _ in PHASES}
    frame_width = frame_height = 0
    started = time.monotonic()
    duration = 9.0
    settle_seconds = 2.0
    aborted = False

    print("TEST INTERACTIF IRIS — suis les consignes affichees dans la fenetre.", flush=True)
    print("Chaque position dure 9 secondes : les 2 premieres servent a bouger, les 7 suivantes a mesurer la stabilite.", flush=True)
    print("Aucune photo/video n'est enregistree. Appuie sur Q pour arreter.", flush=True)
    try:
        detector.open()
        for phase_index, (name, instruction) in enumerate(PHASES):
            calibrator = CameraProjectionCalibrator(window_size=8, min_samples=3)
            measurement_started = False
            phase_start = time.monotonic()
            while time.monotonic() - phase_start < duration:
                ok, frame = cap.read()
                if not ok:
                    continue
                frame_height, frame_width = frame.shape[:2]
                timestamp_ms = int((time.monotonic() - started) * 1000) + 1
                result = detector.detect(frame, timestamp_ms)
                elapsed_phase = time.monotonic() - phase_start
                if elapsed_phase >= settle_seconds and not measurement_started:
                    # Discard estimates from the movement/settling interval.
                    calibrator.reset()
                    measurement_started = True
                sample = {
                    "detected": result.face_count == 1,
                    "matrix": False,
                    "face_transform": False,
                    "projection": False,
                    "head_binding": False,
                    "landmark_count": 0,
                    "points": None,
                }
                if result.face_count == 1:
                    points = result.faces[0]
                    sample["points"] = points
                    sample["landmark_count"] = int(points.shape[0])
                    sample["matrix"] = len(result.facial_transformation_matrices) == 1
                    if sample["matrix"]:
                        matrix = result.facial_transformation_matrices[0]
                        try:
                            build_face_binding(matrix, points)
                            sample["face_transform"] = True
                        except (TypeError, ValueError):
                            pass
                        if measurement_started:
                            projection = calibrator.update(
                                points, matrix, frame_width, frame_height
                            )
                            sample["projection"] = projection is not None
                            if projection is not None:
                                sample["head_binding"] = (
                                    build_head_binding(points, matrix, projection) is not None
                                )
                if elapsed_phase >= settle_seconds:
                    phase_samples[name].append(sample)

                display = cv2.flip(frame, 1)
                if result.face_count == 1:
                    pts = result.faces[0]
                    for index, point in enumerate(pts):
                        x = int((1.0 - float(point[0])) * frame_width)
                        y = int(float(point[1]) * frame_height)
                        if 0 <= x < frame_width and 0 <= y < frame_height:
                            cv2.circle(display, (x, y), 1, (80, 210, 80), -1)
                    for label, index in KEY_IDS.items():
                        point = pts[index]
                        x = int((1.0 - float(point[0])) * frame_width)
                        y = int(float(point[1]) * frame_height)
                        cv2.circle(display, (x, y), 5, (0, 255, 255), -1)
                        cv2.putText(display, label, (x + 6, y - 6),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                                    (0, 255, 255), 1, cv2.LINE_AA)
                cv2.rectangle(display, (0, 0), (frame_width, 78), (20, 20, 20), -1)
                elapsed_phase = time.monotonic() - phase_start
                remaining = max(0, int(duration - elapsed_phase) + 1)
                cv2.putText(display, f"IRIS - ETAPE 1 | {phase_index + 1}/{len(PHASES)} : {name}",
                            (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.75,
                            (255, 255, 255), 2, cv2.LINE_AA)
                phase_hint = "Bouge maintenant" if elapsed_phase < settle_seconds else "Garde la position"
                cv2.putText(display, f"{instruction}  | {phase_hint} ({remaining}s)",
                            (18, 59), cv2.FONT_HERSHEY_SIMPLEX, 0.58,
                            (255, 255, 255), 1, cv2.LINE_AA)
                cv2.imshow("IRIS - Diagnostic des landmarks", display)
                if cv2.waitKey(1) & 0xFF in (ord("q"), ord("Q")):
                    aborted = True
                    break
            if aborted:
                break
    finally:
        detector.close()
        cap.release()
        cv2.destroyAllWindows()

    report = {
        "duration_per_phase_seconds": duration,
        "settling_seconds_excluded": settle_seconds,
        "aborted": aborted,
        "frame_size": [frame_width, frame_height],
        "phases": {
            name: summarize_phase(samples, frame_width, frame_height)
            for name, samples in phase_samples.items()
        },
    }
    report_path = Path("/tmp/iris_face_landmark_stage1_report.json")
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"FRAME_SIZE={frame_width}x{frame_height}", flush=True)
    print(f"REPORT={report_path}", flush=True)
    for name, metrics in report["phases"].items():
        print(
            f"{name}: detect={metrics['detection_rate']:.1%} "
            f"matrix={metrics['matrix_rate']:.1%} "
            f"transform={metrics['valid_face_transform_rate']:.1%} "
            f"projection={metrics['valid_camera_projection_rate']:.1%} "
            f"head={metrics['valid_head_binding_rate']:.1%} "
            f"spread={metrics['median_relative_landmark_spread_px']} "
            f"motion_p95={metrics['p95_frame_to_frame_motion_px']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
