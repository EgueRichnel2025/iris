"""Main PySide6 window for the IRIS camera experience."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time

import cv2
import numpy as np
from PySide6.QtCore import QCoreApplication, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from iris.camera import CameraThread
from iris.vision.geometry_capture import GeometrySessionCapture

try:
    from iris.qt_quick_glasses import GlassesQuickView
except ImportError:
    GlassesQuickView = None

try:
    from iris.qt_quick_cap import CapQuickView
except ImportError:
    CapQuickView = None


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("IRIS — Filtres en temps réel")
        self.setMinimumSize(1120, 760)
        self.resize(1380, 860)
        self.current_frame = None
        self.camera = CameraThread()
        self.glasses_view = None
        self.cap_view = None
        self._geometry_recording_requested = False
        self._geometry_requested_session_id: str | None = None
        self._geometry_capture: GeometrySessionCapture | None = None
        self._geometry_session_root = Path(__file__).resolve().parents[1] / "data" / "sessions"
        self._geometry_last_session_path: Path | None = None
        self._geometry_last_frame_count = 0
        self._geometry_saving = False
        self._capture_mode = "photo"
        self._video_writer = None
        self._video_path: Path | None = None
        self._video_frame_size: tuple[int, int] | None = None
        self._video_frame_count = 0
        self._video_started_at: float | None = None
        self._last_video_frame = None
        self._video_timer = QTimer(self)
        self._video_timer.setInterval(40)
        self._video_timer.timeout.connect(self._record_video_frame)
        self._filter_buttons: list[QToolButton] = []
        self._filter_catalog = (
            ("glasses", "Lunettes", "Monture rectangulaire", "original", "glasses", "✦"),
            ("cap", "Casquette", "Baseball cap", "original", "none", "⌃"),
            ("warm", "Golden", "Lueur chaude", "warm", "none", "☼"),
            ("cool", "Cool", "Teinte froide", "cool", "none", "❄"),
            ("noir", "Noir", "Monochrome", "noir", "none", "◐"),
            ("vivid", "Vivid", "Couleurs intenses", "vivid", "none", "✺"),
            ("soft", "Soft focus", "Flou doux", "soft", "none", "◌"),
            ("original", "Naturel", "Sans effet", "original", "none", "○"),
        )

        self._build_interface()
        self.camera.image_ready.connect(self._show_frame)
        self.camera.video_frame_ready.connect(self._show_video_frame)
        self.camera.face_binding_updated.connect(self._update_glasses_binding)
        self.camera.geometry_frame_ready.connect(self._process_geometry_frame)
        self.camera.camera_projection_updated.connect(self._update_camera_projection)
        self.camera.raw_frame_ready.connect(self._remember_frame)
        self.camera.camera_ready.connect(self._camera_started)
        self.camera.camera_error.connect(self._camera_failed)
        self.camera.fps_updated.connect(self._show_fps)
        self.camera.face_count_updated.connect(self._show_face_count)
        self.camera.head_pose_updated.connect(self._show_head_pose)
        self.camera.vision_error.connect(self._vision_failed)
        QTimer.singleShot(450, self.camera.start)

    def _build_interface(self) -> None:
        """Build the visitor-facing camera, filter and capture experience."""
        self.setStyleSheet("""
            QMainWindow {
                background: #091018;
            }
            QWidget {
                color: #EDF5F5;
                font-family: 'Inter', 'DM Sans', 'DejaVu Sans', sans-serif;
            }
            QLabel { background: transparent; }
            QFrame#topBar { background: #0B141D; border-bottom: 1px solid #253742; }
            QLabel#brand { color: #F1FAF8; font-size: 25px; font-weight: 900; letter-spacing: 2px; }
            QLabel#tagline { color: #718891; font-size: 9px; font-weight: 700; letter-spacing: 2px; }
            QLabel#pageTitle { color: #F0F7F6; font-size: 25px; font-weight: 800; }
            QLabel#subtitle { color: #8DA1AA; font-size: 11px; }
            QLabel#status {
                color: #A9EAD8; background: #122A2B; border: 1px solid #2B5550;
                border-radius: 12px; padding: 8px 12px; font-size: 9px;
                font-weight: 800; letter-spacing: 1px;
            }
            QLabel#visionStatus { color: #A9C5C5; font-size: 9px; font-weight: 700; }
            QFrame#previewPanel {
                background: #101B25; border: 1px solid #2A3E49; border-radius: 21px;
            }
            QLabel#previewEyebrow { color: #88A0A8; font-size: 9px; font-weight: 800; letter-spacing: 1.5px; }
            QLabel#cameraView { background: #111A24; border: 0; border-radius: 15px; color: #9BAEB4; font-size: 13px; }
            QFrame#capturePanel { background: #111D27; border: 1px solid #2A3E49; border-radius: 21px; }
            QLabel#panelEyebrow { color: #78909A; font-size: 9px; font-weight: 800; letter-spacing: 1.4px; }
            QLabel#captureCaption { color: #9BAFB5; font-size: 10px; }
            QLabel#privacyNote { color: #6D828B; font-size: 9px; }
            QPushButton {
                border: 1px solid #344A55; border-radius: 11px; padding: 10px 13px;
                background: #172832; color: #D3E1E3; font-size: 10px; font-weight: 750;
            }
            QPushButton:hover { border-color: #70CDBA; background: #1A333B; }
            QPushButton:disabled { color: #52636B; background: #111B23; border-color: #263640; }
            QPushButton#cameraToggle { background: #172630; border-color: #304651; color: #BFD1D5; padding: 9px 13px; }
            QPushButton#modeButton {
                background: #0C151D; border: 1px solid #2C3F49; color: #81979F;
                padding: 9px 6px; border-radius: 9px; font-size: 9px; font-weight: 850; letter-spacing: 1px;
            }
            QPushButton#modeButton[active="true"] { background: #234442; border-color: #5EBCA9; color: #D5FFF3; }
            QPushButton#captureButton {
                min-width: 88px; max-width: 88px; min-height: 88px; max-height: 88px;
                border: 5px solid #D5FFF0; border-radius: 46px; background: #77DCC5;
                color: #102B28; font-size: 25px; padding: 0;
            }
            QPushButton#captureButton:hover { background: #A0F0DB; border-color: #FFFFFF; }
            QPushButton#captureButton[recording="true"] { background: #FF7897; color: #35121D; border-color: #FFE5EB; }
            QFrame#filterDock { background: transparent; border: 0; }
            QToolButton#filterCard {
                min-width: 64px; max-width: 64px; min-height: 54px; max-height: 54px;
                padding: 1px; border-radius: 12px; background: transparent;
                border: 1px solid transparent; color: #94A8AF;
                font-size: 9px; font-weight: 650;
            }
            QToolButton#filterCard:hover { background: #14242D; border-color: #304651; color: #E6F5F2; }
            QToolButton#filterCard:checked { background: #17302F; border: 1px solid #66CDB7; color: #DFFFF6; }
            QScrollArea { border: 0; background: transparent; }
            QScrollBar:horizontal { height: 5px; background: transparent; margin: 2px 8px 0 8px; }
            QScrollBar::handle:horizontal { background: #38535D; border-radius: 2px; min-width: 30px; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
        """)

        self.setMinimumSize(1000, 690)
        self.resize(1280, 820)
        shell = QWidget()
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame()
        header.setObjectName("topBar")
        header.setFixedHeight(72)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(30, 0, 30, 0)
        header_layout.setSpacing(12)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        brand = QLabel("IRIS")
        brand.setObjectName("brand")
        tagline = QLabel("TRY  ·  CAPTURE  ·  KEEP")
        tagline.setObjectName("tagline")
        brand_box.addWidget(brand)
        brand_box.addWidget(tagline)
        header_layout.addLayout(brand_box)
        header_layout.addStretch(1)
        self.status_label = QLabel("DÉMARRAGE DE LA CAMÉRA")
        self.status_label.setObjectName("status")
        self.status_label.setFixedHeight(34)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.status_label)
        self.vision_label = QLabel("PLACE TON VISAGE DEVANT LA CAMÉRA")
        self.vision_label.setObjectName("visionStatus")
        self.vision_label.setMaximumHeight(24)
        self.vision_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(self.vision_label)
        self.camera_button = QPushButton("Pause caméra")
        self.camera_button.setObjectName("cameraToggle")
        self.camera_button.clicked.connect(self._toggle_camera)
        header_layout.addWidget(self.camera_button)
        outer.addWidget(header)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(30, 22, 30, 18)
        body_layout.setSpacing(15)
        intro = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        page_title = QLabel("Essaie un nouveau look.")
        page_title.setObjectName("pageTitle")
        subtitle = QLabel("Choisis un filtre, regarde le résultat et capture ton moment.")
        subtitle.setObjectName("subtitle")
        title_box.addWidget(page_title)
        title_box.addWidget(subtitle)
        intro.addLayout(title_box)
        intro.addStretch(1)
        self.capture_folder_hint = QLabel("TES CAPTURES RESTENT SUR CET APPAREIL")
        self.capture_folder_hint.setObjectName("panelEyebrow")
        intro.addWidget(self.capture_folder_hint, alignment=Qt.AlignmentFlag.AlignVCenter)
        body_layout.addLayout(intro)

        content_row = QHBoxLayout()
        content_row.setSpacing(18)
        preview_panel = QFrame()
        preview_panel.setObjectName("previewPanel")
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(10, 10, 10, 10)
        preview_layout.setSpacing(8)
        preview_header = QHBoxLayout()
        preview_eyebrow = QLabel("IRIS CAMERA  ·  APERÇU EN DIRECT")
        preview_eyebrow.setObjectName("previewEyebrow")
        preview_header.addWidget(preview_eyebrow)
        preview_header.addStretch(1)
        self.preview_status_label = QLabel("LUNETTES IRIS")
        self.preview_status_label.setObjectName("previewEyebrow")
        preview_header.addWidget(self.preview_status_label)
        preview_layout.addLayout(preview_header)

        self.camera_stack = QStackedWidget()
        self.camera_view = QLabel("Démarrage de la caméra…")
        self.camera_view.setObjectName("cameraView")
        self.camera_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_view.setMinimumSize(620, 430)
        self.camera_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.camera_stack.addWidget(self.camera_view)
        if GlassesQuickView is not None:
            try:
                self.glasses_view = GlassesQuickView()
                self.glasses_view.setMinimumSize(620, 430)
                self.glasses_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                self.camera_stack.addWidget(self.glasses_view)
            except (RuntimeError, FileNotFoundError) as exc:
                self.glasses_view = None
                self.camera_view.setToolTip(f"Rendu AR indisponible : {exc}")
        preview_layout.addWidget(self.camera_stack, 1)
        content_row.addWidget(preview_panel, 1)

        capture_panel = QFrame()
        capture_panel.setObjectName("capturePanel")
        capture_panel.setFixedWidth(204)
        capture_layout = QVBoxLayout(capture_panel)
        capture_layout.setContentsMargins(15, 17, 15, 15)
        capture_layout.setSpacing(13)
        mode_title = QLabel("MODE DE CAPTURE")
        mode_title.setObjectName("panelEyebrow")
        capture_layout.addWidget(mode_title)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(5)
        self.photo_mode_button = QPushButton("PHOTO")
        self.photo_mode_button.setObjectName("modeButton")
        self.photo_mode_button.clicked.connect(lambda: self._set_capture_mode("photo"))
        self.video_mode_button = QPushButton("VIDÉO")
        self.video_mode_button.setObjectName("modeButton")
        self.video_mode_button.clicked.connect(lambda: self._set_capture_mode("video"))
        mode_row.addWidget(self.photo_mode_button)
        mode_row.addWidget(self.video_mode_button)
        capture_layout.addLayout(mode_row)
        capture_layout.addStretch(1)

        self.capture_button = QPushButton("●")
        self.capture_button.setObjectName("captureButton")
        self.capture_button.setEnabled(False)
        self.capture_button.clicked.connect(self._capture_action)
        capture_layout.addWidget(self.capture_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.capture_caption = QLabel("Appuie pour prendre une photo")
        self.capture_caption.setObjectName("captureCaption")
        self.capture_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.capture_caption.setWordWrap(True)
        capture_layout.addWidget(self.capture_caption)
        capture_layout.addStretch(1)

        self.open_folder_button = QPushButton("▣   Mes captures")
        self.open_folder_button.clicked.connect(self._open_capture_folder)
        capture_layout.addWidget(self.open_folder_button)
        self.privacy_note = QLabel("Photos et vidéos enregistrées localement dans le dossier IRIS.")
        self.privacy_note.setObjectName("privacyNote")
        self.privacy_note.setWordWrap(True)
        self.privacy_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        capture_layout.addWidget(self.privacy_note)
        content_row.addWidget(capture_panel)
        body_layout.addLayout(content_row, 1)

        filter_dock = QFrame()
        filter_dock.setObjectName("filterDock")
        filter_dock_layout = QVBoxLayout(filter_dock)
        filter_dock_layout.setContentsMargins(0, 2, 0, 0)
        filter_dock_layout.setSpacing(2)

        dock_header = QHBoxLayout()
        dock_header.addStretch(1)
        dock_title = QLabel("FILTRES")
        dock_title.setObjectName("panelEyebrow")
        dock_header.addWidget(dock_title)
        dock_header.addStretch(1)
        self.filter_count_label = QLabel("")
        self.filter_count_label.setObjectName("privacyNote")
        self.filter_count_label.hide()
        dock_header.addWidget(self.filter_count_label)
        filter_dock_layout.addLayout(dock_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedHeight(64)
        scroll.viewport().setStyleSheet("background: transparent; border: 0;")
        cards_host = QWidget()
        cards_layout = QHBoxLayout(cards_host)
        cards_layout.setContentsMargins(2, 0, 2, 0)
        cards_layout.setSpacing(7)
        cards_layout.addStretch(1)
        for filter_id, label, _subtitle_text, _effect, _accessory, glyph in self._filter_catalog:
            icon_image = QPixmap(28, 28)
            icon_image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(icon_image)
            painter.setPen(QColor("#A9DED2"))
            painter.setFont(QFont("DejaVu Sans", 16, QFont.Weight.DemiBold))
            painter.drawText(icon_image.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
            painter.end()

            button = QToolButton()
            button.setObjectName("filterCard")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIcon(QIcon(icon_image))
            button.setIconSize(QSize(22, 22))
            button.setText(label)
            button.setFixedSize(64, 54)
            button.setCheckable(True)
            button.setChecked(filter_id == "glasses")
            button.clicked.connect(lambda _checked=False, selected_id=filter_id: self._select_filter(selected_id))
            self._filter_buttons.append(button)
            cards_layout.addWidget(button)
        cards_layout.addStretch(1)
        scroll.setWidget(cards_host)
        filter_dock_layout.addWidget(scroll)
        body_layout.addWidget(filter_dock)
        outer.addWidget(body, 1)
        self.setCentralWidget(shell)

        # Internal geometry tools remain available to the test/research workflow,
        # but they are deliberately not part of the visitor experience.
        self.geometry_tools = QWidget(self)
        self.geometry_start_button = QPushButton("Démarrer une session géométrique", self.geometry_tools)
        self.geometry_start_button.clicked.connect(self._start_geometry_recording_from_ui)
        self.geometry_stop_button = QPushButton("Arrêter et sauvegarder", self.geometry_tools)
        self.geometry_stop_button.clicked.connect(self._stop_geometry_recording_from_ui)
        self.geometry_status_label = QLabel("INITIALISATION DE LA CAPTURE GÉOMÉTRIQUE", self.geometry_tools)
        self.pose_label = QLabel("", self.geometry_tools)
        self.fps_label = QLabel("", self.geometry_tools)
        geometry_notice = QLabel(
            "Données biométriques géométriques : landmarks faciaux bruts. "
            "Enregistrement local uniquement ; aucune vidéo ni photo n'est sauvegardée. "
            "Le démarrage est manuel.", self.geometry_tools
        )
        self.geometry_tools.hide()
        if self.glasses_view is not None:
            self.glasses_view.set_glasses_enabled(True)
        self._select_filter("glasses")
        self._set_capture_mode("photo")
        self._update_geometry_recording_controls()

    def _select_filter(self, filter_id: str) -> None:
        """Apply one visitor-facing look (camera effect or 3D accessory)."""
        selected = next((item for item in self._filter_catalog if item[0] == filter_id), None)
        if selected is None:
            return
        _key, label, _subtitle, effect, accessory, _icon = selected
        self.camera.set_effect(effect)
        self.camera.set_accessory(accessory)

        active_view = self.camera_view
        if filter_id == "glasses" and self.glasses_view is not None:
            self.glasses_view.set_glasses_enabled(True)
            active_view = self.glasses_view
        elif filter_id == "cap" and CapQuickView is not None:
            if self.cap_view is None:
                try:
                    self.cap_view = CapQuickView()
                    self.cap_view.setMinimumSize(620, 430)
                    self.cap_view.setSizePolicy(
                        QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
                    )
                    self.camera_stack.addWidget(self.cap_view)
                except (RuntimeError, FileNotFoundError) as exc:
                    self.cap_view = None
                    self.status_label.setToolTip(f"Casquette indisponible : {exc}")
            if self.cap_view is not None:
                self.cap_view.set_cap_enabled(True)
                active_view = self.cap_view
        elif filter_id == "cap":
            self.status_label.setToolTip("Le moteur Qt Quick 3D de la casquette est indisponible.")

        if self.glasses_view is not None and active_view is not self.glasses_view:
            self.glasses_view.set_glasses_enabled(False)
        if self.cap_view is not None and active_view is not self.cap_view:
            self.cap_view.set_cap_enabled(False)
        self.camera_stack.setCurrentWidget(active_view)
        self.preview_status_label.setText(label.upper())
        self._active_filter_id = filter_id
        for button, item in zip(self._filter_buttons, self._filter_catalog):
            active = item[0] == filter_id
            button.setChecked(active)
            button.setProperty("selected", active)
            button.style().unpolish(button)
            button.style().polish(button)

    def _show_video_frame(self, frame: object) -> None:
        active_view = self.camera_stack.currentWidget()
        if active_view is self.glasses_view or active_view is self.cap_view:
            active_view.set_video_frame(frame)

    def _update_glasses_binding(self, binding: object) -> None:
        """Route the live face binding to the selected 3D accessory view."""
        stack = getattr(self, "camera_stack", None)
        active_view = stack.currentWidget() if stack is not None else self.glasses_view
        if active_view is self.glasses_view and self.glasses_view is not None:
            if binding is None:
                self.glasses_view.set_face_binding(None)
            else:
                self.glasses_view.set_face_binding(*binding)
        elif active_view is getattr(self, "cap_view", None) and self.cap_view is not None:
            if binding is None:
                self.cap_view.set_face_binding(None)
            else:
                self.cap_view.set_face_binding(*binding)

    def _update_glasses_pose(self, matrix: object) -> None:
        if self.glasses_view is not None:
            self.glasses_view.set_face_transform(matrix)

    def start_geometry_recording(self, session_id: str | None = None) -> None:
        """Arm an explicit local geometry recording; no recording starts by default."""
        if self.glasses_view is None:
            raise RuntimeError("the live glasses view is unavailable")
        if not self.camera.isRunning():
            raise RuntimeError("start the camera before requesting a geometry session")
        if self._geometry_recording_requested or self._geometry_capture is not None:
            raise RuntimeError("a geometry session is already active")
        if not self.camera.capture_metadata_ready:
            raise RuntimeError("wait until the first camera/MediaPipe frame is processed")
        self._geometry_requested_session_id = session_id
        self._geometry_recording_requested = True
        self._geometry_last_session_path = None
        self._geometry_last_frame_count = 0
        self.geometry_status_label.setToolTip("")
        # Begin the recorded sequence with the same empty pose-smoother state
        # that GeometryReplayProcessor uses at the start of a session.
        self.glasses_view.set_face_binding(None)
        self.camera.set_geometry_stream_enabled(True)
        self._update_geometry_recording_controls()

    def stop_geometry_recording(self) -> Path:
        """Stop the requested session, drain queued frames, and save it locally."""
        self.camera.set_geometry_stream_enabled(False)
        QCoreApplication.processEvents()
        self._geometry_recording_requested = False
        self._geometry_requested_session_id = None
        if self._geometry_capture is None:
            self._update_geometry_recording_controls()
            raise RuntimeError("no geometry session has received frames")
        capture = self._geometry_capture
        self._geometry_capture = None
        self._geometry_saving = True
        self._update_geometry_recording_controls()
        QCoreApplication.processEvents()
        try:
            saved_path = capture.stop_and_save()
        except Exception:
            self._geometry_saving = False
            self._update_geometry_recording_controls()
            raise
        self._geometry_saving = False
        self._geometry_last_session_path = saved_path
        self._geometry_last_frame_count = capture.written_frames
        self._update_geometry_recording_controls()
        return saved_path

    def _process_geometry_frame(self, packet: object) -> None:
        reference = None
        if self.glasses_view is not None:
            if packet.reset_binding:
                self.glasses_view.set_face_binding(None)
            elif packet.binding_landmarks is not None:
                reference = self.glasses_view.set_face_binding(
                    packet.binding_landmarks,
                    packet.face_matrix,
                    packet.projection,
                    frame_id=packet.frame_id,
                    timestamp_ms=packet.timestamp_ms,
                )

        if not self._geometry_recording_requested and self._geometry_capture is None:
            return
        if self._geometry_capture is None:
            capture_metadata = dict(packet.capture_metadata)
            processing = dict(capture_metadata.pop("processing", {}))
            if self.glasses_view is not None:
                processing["pose_alpha"] = float(self.glasses_view._pose_smoother.alpha)
            self._geometry_capture = GeometrySessionCapture(
                self._geometry_session_root,
                packet.frame_width,
                packet.frame_height,
                metadata=capture_metadata,
                model_path=packet.model_path,
                session_id=self._geometry_requested_session_id,
                processing=processing,
            )
            self._update_geometry_recording_controls()
        self._geometry_capture.submit(
            packet.frame_id,
            packet.timestamp_ms,
            packet.landmarks_raw,
            packet.face_matrix,
            t_capture_ns=packet.t_capture_ns,
            t_inference_done_ns=packet.t_inference_done_ns,
            reference=reference,
        )

    def _update_geometry_recording_controls(self) -> None:
        """Reflect camera readiness and explicit session state in the UI."""
        available = self.glasses_view is not None
        camera_ready = self.camera.isRunning() and self.camera.capture_metadata_ready
        active = (
            self._geometry_recording_requested
            or self._geometry_capture is not None
            or self._geometry_saving
        )

        self.geometry_start_button.setEnabled(available and camera_ready and not active)
        self.geometry_stop_button.setEnabled(active and not self._geometry_saving)
        self.geometry_status_label.setProperty("recording", bool(active))

        if not available:
            status = "CAPTURE GÉOMÉTRIQUE INDISPONIBLE"
        elif self._geometry_saving:
            status = "SAUVEGARDE DE LA SESSION EN COURS"
        elif self._geometry_capture is not None:
            status = "ENREGISTREMENT GÉOMÉTRIQUE EN COURS"
        elif self._geometry_recording_requested:
            status = "ARMEMENT — EN ATTENTE DE LA PREMIÈRE FRAME"
        elif not self.camera.isRunning():
            status = "CAMÉRA ARRÊTÉE — SESSION INACTIVE"
        elif not self.camera.capture_metadata_ready:
            status = "INITIALISATION DU SUIVI — PATIENTER"
        elif self._geometry_last_session_path is not None:
            status = (
                f"SESSION SAUVEGARDÉE · {self._geometry_last_frame_count} FRAMES"
            )
        else:
            status = "PRÊT — AUCUNE SESSION EN COURS"

        self.geometry_status_label.setText(status)
        style = self.geometry_status_label.style()
        style.unpolish(self.geometry_status_label)
        style.polish(self.geometry_status_label)

    def _start_geometry_recording_from_ui(self) -> None:
        """Start only after an explicit click on the geometry-session control."""
        try:
            self.start_geometry_recording()
        except (RuntimeError, ValueError) as exc:
            self.geometry_status_label.setToolTip(str(exc))
            self._update_geometry_recording_controls()

    def _stop_geometry_recording_from_ui(self) -> None:
        """Save an active session, or report cancellation before its first frame."""
        try:
            saved_path = self.stop_geometry_recording()
        except RuntimeError as exc:
            self.geometry_status_label.setToolTip(str(exc))
            self._geometry_last_session_path = None
            self._geometry_last_frame_count = 0
            self._update_geometry_recording_controls()
            if "no geometry session" in str(exc):
                self.geometry_status_label.setText("SESSION ANNULÉE — AUCUNE FRAME REÇUE")
        except Exception as exc:
            self.geometry_status_label.setText("ÉCHEC DE LA SAUVEGARDE")
            self.geometry_status_label.setToolTip(str(exc))
        else:
            self.geometry_status_label.setToolTip(str(saved_path))

    def _update_camera_projection(
        self, vertical_fov: float, principal_x: float, principal_y: float
    ) -> None:
        active_view = self.camera_stack.currentWidget()
        if active_view is self.glasses_view and self.glasses_view is not None:
            self.glasses_view.set_camera_projection(
                vertical_fov, principal_x, principal_y
            )
        elif active_view is self.cap_view and self.cap_view is not None:
            self.cap_view.set_camera_projection(
                vertical_fov, principal_x, principal_y
            )

    def _show_frame(self, image: QImage) -> None:
        pixmap = QPixmap.fromImage(image).scaled(
            self.camera_view.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.camera_view.setPixmap(pixmap)
        self.capture_button.setEnabled(self.camera.isRunning())

    def _remember_frame(self, frame: object) -> None:
        self.current_frame = frame
        self._update_geometry_recording_controls()

    def _camera_started(self, _message: str) -> None:
        self.status_label.setText("CAMÉRA ACTIVE")
        self.camera_button.setText("Pause caméra")
        self.camera_button.setEnabled(True)
        self._update_geometry_recording_controls()

    def _camera_failed(self, message: str) -> None:
        self.status_label.setText("CAMÉRA INDISPONIBLE")
        self.camera_view.setText(message)
        self.camera_stack.setCurrentWidget(self.camera_view)
        self.capture_button.setEnabled(False)
        self.camera_button.setText("Réessayer")
        self._update_geometry_recording_controls()

    def _show_fps(self, fps: float) -> None:
        self.fps_label.setText(f"{fps:.0f} FPS")

    def _show_face_count(self, count: int) -> None:
        self.vision_label.setText(
            "VISAGE DÉTECTÉ" if count else "PLACE TON VISAGE DEVANT LA CAMÉRA"
        )

    def _show_head_pose(self, yaw: float, pitch: float, roll: float) -> None:
        self.pose_label.setText(f"YAW {yaw:+.0f}° · PITCH {pitch:+.0f}° · ROLL {roll:+.0f}°")

    def _vision_failed(self, message: str) -> None:
        self.vision_label.setText("SUIVI FACIAL INDISPONIBLE")
        self.vision_label.setToolTip(message)

    def _capture_output_dir(self) -> Path:
        output_dir = Path.home() / "Pictures" / "IRIS"
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _capture_frame_bgr(self) -> np.ndarray | None:
        """Capture the actual preview, including the Qt Quick 3D glasses."""
        active_view = self.camera_stack.currentWidget()
        if active_view is self.glasses_view or active_view is self.cap_view:
            grab = getattr(active_view, "grabFramebuffer", None)
            if not callable(grab):
                return None
            image = grab()
            if image.isNull():
                return None
            image = image.convertToFormat(QImage.Format.Format_RGBA8888)
            width, height = image.width(), image.height()
            pixels = np.frombuffer(
                image.constBits(), dtype=np.uint8, count=image.sizeInBytes()
            ).reshape(height, width, 4)
            return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)
        if self.current_frame is None:
            return None
        frame = np.asarray(self.current_frame)
        if frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
            return None
        return frame.copy()

    def _show_capture_result(self, title: str, path: Path, frame: np.ndarray | None = None) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(500)
        dialog.setStyleSheet("""
            QDialog { background: #101B25; color: #EDF5F5; }
            QLabel#resultTitle { color: #F0F8F6; font-size: 18px; font-weight: 800; }
            QLabel#resultPath { color: #8FA5AD; font-size: 10px; }
            QPushButton { background: #172832; border: 1px solid #344A55;
                border-radius: 10px; padding: 10px 14px; color: #D3E1E3; font-size: 10px; }
            QPushButton#saveAction { background: #77DCC5; border-color: #77DCC5;
                color: #102B28; font-weight: 850; }
        """)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("resultTitle")
        layout.addWidget(heading)
        if frame is not None:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            height, width, _ = rgb.shape
            image = QImage(rgb.data, width, height, width * 3, QImage.Format.Format_RGB888).copy()
            preview = QLabel()
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setPixmap(QPixmap.fromImage(image).scaled(
                460, 260, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            layout.addWidget(preview)
        location = QLabel(str(path))
        location.setObjectName("resultPath")
        location.setWordWrap(True)
        layout.addWidget(location)
        actions = QHBoxLayout()
        actions.addStretch(1)
        folder_button = QPushButton("Ouvrir le dossier")
        folder_button.setObjectName("saveAction")
        folder_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        )
        close_button = QPushButton("Fermer")
        close_button.clicked.connect(dialog.accept)
        actions.addWidget(folder_button)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        dialog.exec()

    def _capture_photo(self) -> None:
        frame = self._capture_frame_bgr()
        if frame is None:
            self.status_label.setText("EN ATTENTE DE LA CAMÉRA")
            return
        destination = self._capture_output_dir() / (
            f"iris-photo-{datetime.now():%Y%m%d-%H%M%S-%f}.jpg"
        )
        if cv2.imwrite(str(destination), frame, [cv2.IMWRITE_JPEG_QUALITY, 95]):
            self.status_label.setText("PHOTO ENREGISTRÉE")
            self._show_capture_result("Ta photo est enregistrée", destination, frame)
        else:
            self.status_label.setText("ÉCHEC DE LA CAPTURE")

    def _start_video_recording(self) -> None:
        frame = self._capture_frame_bgr()
        if frame is None:
            self.status_label.setText("EN ATTENTE DE LA CAMÉRA")
            return
        height, width = frame.shape[:2]
        width -= width % 2
        height -= height % 2
        if width < 2 or height < 2:
            self.status_label.setText("FORMAT VIDÉO INDISPONIBLE")
            return
        destination = self._capture_output_dir() / (
            f"iris-video-{datetime.now():%Y%m%d-%H%M%S-%f}.mp4"
        )
        writer = cv2.VideoWriter(
            str(destination), cv2.VideoWriter_fourcc(*"mp4v"), 24.0, (width, height)
        )
        if not writer.isOpened():
            writer.release()
            destination.unlink(missing_ok=True)
            self.status_label.setText("ENREGISTREMENT VIDÉO INDISPONIBLE")
            return
        self._video_writer = writer
        self._video_path = destination
        self._video_frame_size = (width, height)
        self._video_frame_count = 0
        self._video_started_at = time.monotonic()
        self._last_video_frame = None
        self._video_timer.start()
        self.capture_button.setText("■")
        self.capture_button.setProperty("recording", True)
        self.capture_button.style().unpolish(self.capture_button)
        self.capture_button.style().polish(self.capture_button)
        self.capture_caption.setText("Enregistrement · appuie pour arrêter")
        self.status_label.setText("ENREGISTREMENT VIDÉO")
        self.camera_button.setEnabled(False)

    def _record_video_frame(self) -> None:
        if self._video_writer is None or self._video_frame_size is None:
            return
        frame = self._capture_frame_bgr()
        if frame is None:
            return
        width, height = self._video_frame_size
        if frame.shape[1] != width or frame.shape[0] != height:
            frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        self._video_writer.write(frame)
        self._video_frame_count += 1
        self._last_video_frame = frame.copy()
        elapsed = int(time.monotonic() - (self._video_started_at or time.monotonic()))
        self.capture_caption.setText(
            f"Enregistrement · {elapsed // 60:02d}:{elapsed % 60:02d} · arrêter"
        )

    def _stop_video_recording(self, *, show_result: bool = True) -> None:
        if self._video_writer is None:
            return
        self._video_timer.stop()
        writer = self._video_writer
        self._video_writer = None
        writer.release()
        destination = self._video_path
        frame = self._last_video_frame
        frame_count = self._video_frame_count
        self._video_path = None
        self._video_frame_size = None
        self._video_started_at = None
        self._last_video_frame = None
        self._video_frame_count = 0
        self.camera_button.setEnabled(True)
        self.capture_button.setText("●")
        self.capture_button.setProperty("recording", False)
        self.capture_button.style().unpolish(self.capture_button)
        self.capture_button.style().polish(self.capture_button)
        self.capture_caption.setText("Appuie pour commencer à filmer")
        if destination is None or frame_count == 0:
            if destination is not None:
                destination.unlink(missing_ok=True)
            self.status_label.setText("AUCUNE VIDÉO ENREGISTRÉE")
            return
        self.status_label.setText("VIDÉO ENREGISTRÉE")
        if show_result:
            self._show_capture_result("Ta vidéo est enregistrée", destination, frame)

    def _capture_action(self) -> None:
        if self._capture_mode == "photo":
            self._capture_photo()
        elif self._video_writer is None:
            self._start_video_recording()
        else:
            self._stop_video_recording(show_result=True)

    def _set_capture_mode(self, mode: str) -> None:
        if mode not in {"photo", "video"}:
            raise ValueError("capture mode must be 'photo' or 'video'")
        if self._video_writer is not None and mode != "video":
            self._stop_video_recording(show_result=True)
        self._capture_mode = mode
        photo = mode == "photo"
        for button, active in (
            (self.photo_mode_button, photo), (self.video_mode_button, not photo)
        ):
            button.setProperty("active", active)
            button.style().unpolish(button)
            button.style().polish(button)
        self.capture_button.setText("●")
        self.capture_button.setProperty("recording", False)
        self.capture_button.style().unpolish(self.capture_button)
        self.capture_button.style().polish(self.capture_button)
        self.capture_caption.setText(
            "Appuie pour prendre une photo" if photo
            else "Appuie pour commencer à filmer"
        )

    def _open_capture_folder(self) -> None:
        output_dir = self._capture_output_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir)))

    def _toggle_camera(self) -> None:
        if self.camera.isRunning():
            if self._video_writer is not None:
                self._stop_video_recording(show_result=True)
            self.camera.stop()
            QCoreApplication.processEvents()
            if self._geometry_capture is not None:
                self.stop_geometry_recording()
            else:
                self.camera.set_geometry_stream_enabled(False)
                self._geometry_recording_requested = False
                self._geometry_requested_session_id = None
            self.camera_button.setText("Reprendre la caméra")
            self.capture_button.setEnabled(False)
            self.camera_view.clear()
            self.camera_view.setText("Caméra en pause")
            self.camera_stack.setCurrentWidget(self.camera_view)
            if self.glasses_view is not None:
                self.glasses_view.set_face_transform(None)
            if self.cap_view is not None:
                self.cap_view.set_face_binding(None)
            self.status_label.setText("CAMÉRA EN PAUSE")
            self.vision_label.setText("APPUIE SUR REPRENDRE POUR CONTINUER")
            self._update_geometry_recording_controls()
        else:
            self.camera_view.setText("Démarrage de la caméra…")
            self.status_label.setText("DÉMARRAGE DE LA CAMÉRA")
            self.vision_label.setText("PLACE TON VISAGE DEVANT LA CAMÉRA")
            self.camera_button.setText("Pause caméra")
            self.camera.start()
            self._select_filter(getattr(self, "_active_filter_id", "glasses"))
            self._update_geometry_recording_controls()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._video_writer is not None:
            self._stop_video_recording(show_result=False)
        if self.camera.isRunning():
            self.camera.stop()
            QCoreApplication.processEvents()
        if self._geometry_capture is not None:
            self.stop_geometry_recording()
        else:
            self.camera.set_geometry_stream_enabled(False)
            self._geometry_recording_requested = False
            self._geometry_requested_session_id = None
        event.accept()
