"""gui/window.py — MainWindow — lays the HUD out and owns every signal the rest of the app talks to.

Split out of ui.py; behaviour unchanged."""
from __future__ import annotations
from core.swallowed import note as _swallowed

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEvent, QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QGridLayout, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

from gui.theme import (
    API_FILE,
    APP_PROTOCOL,
    APP_VERSION,
    C,
    CONFIG_DIR,
    DEFAULT_UI_COLOR,
    HAVE_VIDEO,
    QAudioOutput,
    QGraphicsVideoItem,
    QMediaPlayer,
    _DEFAULT_H,
    _DEFAULT_W,
    _LEFT_W,
    _MIN_H,
    _MIN_W,
    _OS,
    _RIGHT_W,
    _read_full_config,
    apply_ui_accent,
    current_palette,
    retheme_all_widgets,
)
from gui.metrics import (
    _metrics,
)
from gui.hud import (
    HudCanvas,
)
from gui.widgets import (
    FileDropZone,
    LogWidget,
    MetricBar,
    _CameraPreview,
    _FILE_ICONS,
    _file_category,
    _fmt_size,
)
from gui.overlays import (
    AudioDeviceOverlay,
    ClipboardPanel,
    ConfirmBanner,
    CustomizeOverlay,
    MemoryOverlay,
    PluginManagerOverlay,
    PluginSettingsOverlay,
    RemoteKeyOverlay,
    SetupOverlay,
)
from gui.providers_panel import (
    ProvidersOverlay,
)


from gui.style import DISPLAY_CSS, btn_css, hud_font, px_font, scroll_css
from gui.location_map import LocationPanel
from gui.widgets import (ArcLogo, CommandFrame, DataRow, DockBar, DockDivider, HeaderBar,
                         HoloPanel, IconButton, PanelText, RingGauge, RoutineRow, Sparkline,
                         StateChip, StatusStrip, TaskRow)


class MainWindow(QMainWindow):
    _DOCK_H = 68          # height of the floating command capsule
    _CARD_GAP = 22        # space between floating cards and the window edge
    _request_update_sig = pyqtSignal()
    _update_progress_sig = pyqtSignal(str)
    _update_done_sig = pyqtSignal(bool, str)
    _update_approval_sig = pyqtSignal(object)      # a signed release waits for the owner's OK
    _remote_update_sig = pyqtSignal()   # an update asked for from another device
    _close_assistant_sig = pyqtSignal()
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _engine_status_sig = pyqtSignal(str, str)
    _mode_note_sig  = pyqtSignal(str)        # a standing mode beside the state: quiet, meeting …
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _tool_approval_sig = pyqtSignal(object, object)   # (report, decided) — a learned tool awaits the user
    _audit_sig      = pyqtSignal(bool)       # open the system audit page (True: run it now)
    _world_map_sig = pyqtSignal(bool)
    _map_search_sig = pyqtSignal(object, str)
    _route_choices_sig = pyqtSignal(object)
    _route_result_sig = pyqtSignal(object)
    _map_places_sig = pyqtSignal(object)
    _prototype_sig = pyqtSignal(str)
    _holo_desk_sig = pyqtSignal(object)
    _scan_research_sig = pyqtSignal(str, bool)
    _scan_research_result_sig = pyqtSignal(int, str, object)
    _page_gesture_sig = pyqtSignal(int, int)
    _gesture_finished_sig = pyqtSignal(int, str)
    _scan_request_sig = pyqtSignal()
    _scan_result_sig = pyqtSignal(bytes, object)
    _codejob_sig    = pyqtSignal(object)     # dev_agent job state — live coding panel
    _code_holo_sig  = pyqtSignal(object)     # coding agent events — hologram over the HUD
    _hud_card_sig   = pyqtSignal(object)     # one HUD card (core/hud_cards.py) — thread-safe
    _ar_sig         = pyqtSignal(object)     # AR HUD pages over the camera (gui/ar_view.py)
    _ar_cmd_sig     = pyqtSignal(str)        # "next" | "prev" | "close"
    _agent_window_sig = pyqtSignal(bool)     # screen agent working: step out of its way (True) / come back
    _agent_overlay_sig = pyqtSignal(str, object)   # screen agent: status | ring | hide (gui/agent_overlay.py)
    _debate_sig     = pyqtSignal(str, object)  # Tartışma Odası: command, data (gui/debate_room.py)
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _video_open_sig  = pyqtSignal(str, str, bool, str)  # video, title, muted, audio
    _image_open_sig  = pyqtSignal(str, str)   # still picture on the HUD: path, title
    _web_open_sig    = pyqtSignal(str, str)   # live web page on the HUD: url, title
    _wake_btns_sig   = pyqtSignal()          # wake state resolved off-thread
    _video_close_sig = pyqtSignal()
    _video_mute_sig  = pyqtSignal(bool)
    _video_seek_sig  = pyqtSignal(float, bool)          # seconds, relative
    _video_pause_sig = pyqtSignal(bool)
    _clipboard_sig  = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig    = pyqtSignal(str, str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload
    _control_center_sig = pyqtSignal(bool)   # open / close the Control Centre
    _chess_sig = pyqtSignal(bool)            # open / close the chess board

    def __init__(self, face_path: str):
        super().__init__()
        self._face_path = face_path

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name: str = "FRIDAY"
        _display = self._assistant_name.upper()

        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        # A colour saved under an older design (Gece Moru's violet) was a choice
        # for THAT design; ARC MAVİ starts from its own cyan unless the user
        # picks a colour again under it.
        apply_ui_accent(DEFAULT_UI_COLOR)
        if _cfg.get("ui_design") == "arc-mavi-v1" and _ui_color:
            apply_ui_accent(_ui_color)

        self.setWindowTitle(self._wordmark(_display))
        self.setMinimumSize(_MIN_W, _MIN_H)
        # Fit 1080p work areas and scaled Windows desktops.
        screen = self.screen().availableGeometry()
        self.resize(min(_DEFAULT_W, max(_MIN_W, screen.width() - 48)),
                    min(_DEFAULT_H, max(_MIN_H, screen.height() - 64)))
        self.move(screen.x() + (screen.width() - self.width()) // 2,
                  screen.y() + (screen.height() - self.height()) // 2)

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop FRIDAY mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by FridayLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by FridayLive
        self._wake_busy = False
        self._wake_feedback = ""
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by FridayLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._muted            = False
        self._conversation_state = "INITIALISING"
        self._engine_phase = "initial"
        self._active_engine_mode = "unknown"
        self._realtime_mode = False
        self._realtime_mic_permitted = False
        self._voice_ptt = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None

        central = QWidget()
        central.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        # The centre takes the whole width. The old side columns are floating
        # glass cards now (systems on the left, conversation on the right) and
        # the command line lives in a dock at the bottom; the bottom margin
        # keeps the dock from covering the content panel.
        body = QHBoxLayout()
        self._body_lay = body
        body.setContentsMargins(28, 14, 28, self._DOCK_H + 40)
        body.setSpacing(0)

        # Systems, telemetry, status and tasks: a card that floats on the left.
        self._left_panel = self._build_left_panel()

        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()

        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet("background: #000308;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(0, 0, 0, 0)
        _cam_v.setSpacing(0)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(8, 5, 8, 5)
        _cam_title = QLabel("◈  KAMERA GÖRÜNTÜSÜ")
        _cam_title.setFont(hud_font(8, QFont.Weight.Bold))
        _cam_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = QPushButton("✕  KAPAT")
        _cam_x.setFont(hud_font(8, QFont.Weight.Bold))
        _cam_x.setCursor(Qt.CursorShape.PointingHandCursor)
        _cam_x.setStyleSheet(f"""
            QPushButton {{
                color: {C.TEXT_DIM}; background: transparent;
                border: none; padding: 2px 6px;
            }}
            QPushButton:hover {{ color: {C.PRI}; }}
        """)
        _cam_x.clicked.connect(self.stop_camera_stream)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # ── Video surface ────────────────────────────────────────────────
        # Built exactly like the camera page above and stacked beside it,
        # because it is the same idea: something takes the centre of the HUD
        # for a while and then gives it back. Sharing the stack rather than
        # inventing a second mechanism means the avatar, the camera and a video
        # can never be on screen at once.
        self._video_split = False        # is the sound a separate stream?
        self._video_auto_muted = False   # did FRIDAY close the mic, or the user?
        # A plain flag rather than reading the widget. video_is_playing() is
        # called from plugin threads, and reading a widget's state from one is
        # not something to rely on; an attribute is.
        self._video_on = False
        self._video_cont = QWidget()
        self._video_cont.setStyleSheet(f"background: {C.BG};")
        _vid_v = QVBoxLayout(self._video_cont)
        _vid_v.setContentsMargins(8, 6, 8, 8)
        _vid_v.setSpacing(4)

        _vid_hdr = QHBoxLayout()
        self._video_title = QLabel("▶  VİDEO")
        self._video_title.setFont(hud_font(9, QFont.Weight.Bold))
        self._video_title.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        _vid_hdr.addWidget(self._video_title)
        _vid_hdr.addStretch()

        def _vid_btn(text: str) -> QPushButton:
            b = QPushButton(text)
            b.setFont(hud_font(8, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(f"""
                QPushButton {{
                    color: {C.TEXT_DIM}; background: transparent;
                    border: none; padding: 2px 6px;
                }}
                QPushButton:hover {{ color: {C.PRI}; }}
            """)
            return b

        # Muted is the default and the button says so, because a soundtrack
        # talking over FRIDAY is the one way this feature could make the
        # assistant worse rather than better.
        self._video_mute_btn = _vid_btn("🔇  SES KAPALI")
        self._video_mute_btn.clicked.connect(self._toggle_video_mute)
        _vid_hdr.addWidget(self._video_mute_btn)

        _vid_x = _vid_btn("✕  KAPAT")
        _vid_x.clicked.connect(self.stop_video)
        _vid_hdr.addWidget(_vid_x)
        _vid_v.addLayout(_vid_hdr)

        # A GRAPHICS ITEM, NOT A QVideoWidget.
        #
        # QVideoWidget gets a native window of its own, and a native window
        # is painted by the compositor above every ordinary widget that
        # shares the screen with it — so the settings drawer opened
        # *underneath* the video and raise_() could not help, because the
        # two are not in the same painting order at all. A video item drawn
        # into a QGraphicsView goes through Qt's own painter like any other
        # widget, and anything laid over it stays over it.
        #
        # The surface is built whether or not Qt can play video, because a
        # STILL PICTURE needs a scene and a view and nothing else. A Qt
        # install without the multimedia plugins can still put a photo where
        # the avatar sits, and `generate_image` has been looking for somewhere
        # to show its own output since an earlier release.
        self._video_scene = QGraphicsScene(self)
        self._image_item = QGraphicsPixmapItem()
        self._image_item.setTransformationMode(
            Qt.TransformationMode.SmoothTransformation)
        self._image_item.setVisible(False)
        self._video_scene.addItem(self._image_item)
        self._video_widget = QGraphicsView(self._video_scene)
        self._video_widget.setStyleSheet("background: #000; border: none;")
        self._video_widget.setFrameShape(QGraphicsView.Shape.NoFrame)
        self._video_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _vid_v.addWidget(self._video_widget, stretch=1)

        # Initializing an audio backend can fail on machines without a sound
        # server. Defer it until the first video; still images need no backend.
        self._video_item = None
        self._video_player = None
        self._video_audio = None
        self._video_sound = None
        self._video_sound_out = None
        self._video_sync = None

        # Stack: 0 = animated HUD, 1 = live camera, 2 = video
        self._hud_cam_stack = QStackedWidget()
        # A full page (workspace, audit…) re-lays out the bottom bars so it gets the height.
        self._hud_cam_stack.currentChanged.connect(lambda _i: QTimer.singleShot(0, self._fit_side_columns))
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)
        self._hud_cam_stack.addWidget(self._video_cont)

        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setHandleWidth(10)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{ background: transparent; }}
            QSplitter::handle:hover {{ background: {C.PRI_GHO}; }}
        """)
        self._center_split.addWidget(self._hud_cam_stack)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        body.addWidget(self._center_split, stretch=5)

        # Conversation log and file drop: a card that floats on the right.
        self._right_panel = self._build_right_panel()

        root.addLayout(body, stretch=1)
        # The status strip is still built (other code updates it) but the
        # dock and the top bar carry what it used to say.
        self._build_footer().hide()

        # Floating layer: cards and the dock sit above the centre.
        for card in (self._left_panel, self._right_panel):
            card.setParent(central)
        self._dock = self._build_dock()
        self._dock.setParent(central)
        self._build_rose_navigation(central)
        self._build_rose_home()
        self._set_card_open(self._left_panel, False)
        self._set_card_open(self._right_panel, False)
        self._dock.show()

        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._ctrl_drawer = self._build_controls_drawer()
        self._warm_wake_state()
        self._update_autostart_btn(self._check_autostart())
        QTimer.singleShot(4000, self._refresh_shortcut_icon)
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())

        self._log._ai_name_lc = self._assistant_name.lower()

        # Metric update timer
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._close_assistant_sig.connect(self.close)
        self._request_update_sig.connect(self._start_update)
        self._update_progress_sig.connect(self._update_progress)
        self._update_done_sig.connect(self._update_done)
        self._update_approval_sig.connect(self._ask_release_approval)
        self._remote_update_sig.connect(self._start_update)
        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)
        self._engine_status_sig.connect(self._apply_engine_status)
        self._mode_note_sig.connect(self._apply_mode_note)
        self._scan_generation = 0
        self._gesture_generation = 0
        self._gesture_thread = None
        self._gesture_stop = threading.Event()
        self._scan_research_sig.connect(self._research_scan)
        self._scan_research_result_sig.connect(self._show_scan_research)
        self._page_gesture_sig.connect(self._turn_book_by_gesture)
        self._gesture_finished_sig.connect(self._gesture_finished)
        self._hud_cam_stack.currentChanged.connect(self._stop_gestures_outside_book)
        self._hud_cam_stack.currentChanged.connect(lambda _:self._fit_side_columns())
        self._scan_request_sig.connect(self._start_camera_scan)
        self._scan_result_sig.connect(self._show_camera_scan)
        self._content_sig.connect(self._show_content)
        self._tool_approval_sig.connect(self._ask_tool_approval)
        self._audit_sig.connect(lambda run: self._open_audit_page(run=False) if not run else (self._open_audit_page(), self._audit_page.start()))
        self._prototype_sig.connect(self._open_prototype)
        self._holo_desk_sig.connect(self._holo_desk_command)
        self._map_places_sig.connect(self._show_map_places)
        self._route_choices_sig.connect(self._choose_route)
        self._route_result_sig.connect(self._show_route)
        self._world_map_sig.connect(self._show_world_map)
        self._map_search_sig.connect(self._finish_map_search)
        self._codejob_sig.connect(self._show_code_job)
        self._code_holo_sig.connect(self._on_code_holo_event)
        self._hud_card_sig.connect(self._show_hud_card)
        self._ar_sig.connect(self._show_ar)
        self._ar_cmd_sig.connect(self._ar_command)
        self._debate_sig.connect(self._debate_command)
        self._agent_window_sig.connect(self._step_aside)
        self._agent_overlay_sig.connect(self._agent_overlay_cmd)
        try:
            from gui.click_fx import reveal as _reveal
            self._hud_cam_stack.currentChanged.connect(
                lambda _i: _reveal(self._hud_cam_stack))
        except Exception as exc:
            print(f"[UI] page reveal unavailable: {exc}")
        try:
            from core import friday_agent as _agent
            listener = self._code_holo_sig.emit
            _agent.add_listener(listener)
            self.destroyed.connect(lambda *_a, _f=listener: _agent.remove_listener(_f))
        except Exception as exc:
            print(f"[UI] coding hologram unavailable: {exc}")
        try:
            from gui.click_fx import install as _install_click_fx
            _install_click_fx()
        except Exception as exc:
            print(f"[UI] click effects unavailable: {exc}")
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._wake_btns_sig.connect(self._refresh_wake_btns)
        self._video_open_sig.connect(self._on_video_open)
        self._image_open_sig.connect(self._on_image_open)
        self._web_open_sig.connect(self._open_web)
        self._video_close_sig.connect(self._on_video_close)
        self._video_mute_sig.connect(self._on_video_mute)
        self._video_seek_sig.connect(self._on_video_seek)
        self._video_pause_sig.connect(self._on_video_pause)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._control_center_sig.connect(self._set_control_center)
        self._chess_sig.connect(self._set_chess)
        self._cam_stop = threading.Event()

        # Camera preview overlay (child of central widget, positioned in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())

        # Clipboard panel (child of central widget, bottom-center)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        self._overlay: SetupOverlay | None = None
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._escape)
        sc_world = QShortcut(QKeySequence("Ctrl+Shift+O"), self)
        sc_world.activated.connect(lambda: self._show_world_map(True))
        sc_holo = QShortcut(QKeySequence("Ctrl+Shift+H"), self)
        sc_holo.activated.connect(lambda: self._holo_desk_command({"params":{"mode":"open"}}))

        self._studio_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        self._studio_shortcut.activated.connect(self._open_thinking_studio)

    def _open_thinking_studio(self):
        from gui.thinking_studio_panel import ThinkingStudioDialog
        def send(command):
            if self.on_text_command:
                threading.Thread(target=self.on_text_command, args=(command,), daemon=True).start()
        dialog = ThinkingStudioDialog(self, send)
        dialog.exec()


    def _open_prototype(self, text: str) -> None:
        from gui.prototype_panel import PrototypePanel

        panel = getattr(self, "_prototype_panel", None)
        if panel is None:
            panel = self._prototype_panel = PrototypePanel(self._hud_cam_stack)
            panel.back_requested.connect(lambda: self._hud_cam_stack.setCurrentWidget(self.hud))
            self._hud_cam_stack.addWidget(panel)
        self._hud_cam_stack.setCurrentWidget(panel)
        panel.show_html(text)

    def _open_web(self, url: str, title: str) -> None:
        """A live site on the HUD (sites FRIDAY built). Back / stop closes it."""
        from gui.web_panel import WebPanel

        panel = getattr(self, "_web_panel", None)
        if panel is None:
            panel = self._web_panel = WebPanel(self._hud_cam_stack)
            panel.back_requested.connect(self._close_web)
            self._hud_cam_stack.addWidget(panel)
        if getattr(self, "_video_on", False) or getattr(self, "_video_kind", ""):
            self._on_video_close()
        self._hud_cam_stack.setCurrentWidget(panel)
        panel.show_url(url, title)

    def _close_web(self) -> None:
        panel = getattr(self, "_web_panel", None)
        if panel is not None:
            panel.clear()
        self._hud_cam_stack.setCurrentWidget(self.hud)

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - self._right_inset() - pw - 22,
            cw.height() - ph - self._DOCK_H - 44,
            pw, ph,
        )

    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._latest_scan_frame = b""
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            self._latest_scan_frame = b""
            if self._hud_cam_stack.currentIndex() == 1:
                self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        self._latest_scan_frame = data
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )

    def start_camera_stream(self) -> None:
        self._gesture_stop.set()
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                from memory.config_manager import read_config
                cfg = read_config(CONFIG_DIR / "api_keys.json")
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    def _start_camera_scan(self):
        if getattr(self, "_desktop_scan_busy", False):
            self._log.append_log("SYS: Kamera taraması devam ediyor.")
            return
        from core.camera_scan import analyze, ScanBusy

        frame = getattr(self, "_latest_scan_frame", b"")
        camera_open = self._hud_cam_stack.currentIndex() == 1
        if camera_open and not frame:
            self._log.append_log("SYS: Kamera henüz görüntü vermedi. Tekrar dene.")
            return
        self._gesture_stop.set()
        self._desktop_scan_busy = True
        self._log.append_log("SYS: Kamera görüntüsü analiz ediliyor…")

        def worker():
            try:
                data = frame if camera_open else self._capture_scan_frame()
                jpeg, result = analyze(data, "Bilgisayar kamerası")
            except ScanBusy as exc:
                jpeg, result = b"", {"source": "Bilgisayar kamerası", "notice": str(exc)}
            except Exception:
                jpeg, result = b"", {
                    "source": "Bilgisayar kamerası",
                    "notice": "Kamera görüntüsü alınamadı. Bağlantıyı ve kamera iznini kontrol et.",
                }
            finally:
                self._scan_result_sig.emit(jpeg, result)

        try:
            threading.Thread(target=worker, daemon=True, name="friday-camera-scan").start()
        except RuntimeError:
            self._desktop_scan_busy = False
            self._log.append_log("SYS: Kamera taraması başlatılamadı.")

    @staticmethod
    def _capture_scan_frame():
        from actions.screen_processor import _capture_camera

        return _capture_camera()[0]

    def _show_camera_scan(self, jpeg, result):
        if result["source"] == "Bilgisayar kamerası":
            self._desktop_scan_busy = False
        if self._video_on:
            self._on_video_close()
        if not hasattr(self, "_scan_panel"):
            from gui.scan_panel import ScanPanel

            self._scan_panel = ScanPanel(self._hud_cam_stack)
            self._scan_panel.research_requested.connect(self._research_scan)
            self._scan_panel.back_requested.connect(lambda: self._hud_cam_stack.setCurrentIndex(0))
            self._hud_cam_stack.addWidget(self._scan_panel)
        self._cam_stop.set()
        self._scan_generation += 1
        self._scan_panel.show_scan(jpeg, result)
        self._hud_cam_stack.setCurrentWidget(self._scan_panel)

    def _research_scan(self, subject, book):
        scan = getattr(self, "_scan_panel", None)
        if scan is None:
            self._log.append_log("SYS: Önce bir kamera taraması yap.")
            return
        subject = subject.strip()[:180]
        selected = scan.books.currentText().strip()[:180]
        author = scan.books.currentData() if book and (not subject or subject == selected) else ""
        if book and not subject:
            subject = selected
        if not subject:
            self._hud_cam_stack.setCurrentWidget(scan)
            scan.research_status.setText("Araştırılacak başlığı veya nesnenin adını yaz.")
            return
        if getattr(self, "_research_busy", False):
            scan.research_status.setText("Önceki araştırma sürüyor.")
            return
        self._research_busy = True
        generation = self._scan_generation
        self._hud_cam_stack.setCurrentWidget(scan)
        scan.research_status.setText("Web kaynakları aranıyor…")

        def worker():
            from core.scan_research import research
            try:
                pages = research(subject, author or "", book)
            except Exception:
                pages = []
            self._scan_research_result_sig.emit(generation, subject, pages)

        try:
            threading.Thread(target=worker, daemon=True, name="friday-scan-research").start()
        except RuntimeError:
            self._research_busy = False
            scan.research_status.setText("Araştırma başlatılamadı.")

    def _show_scan_research(self, generation, subject, pages):
        self._research_busy = False
        if generation != self._scan_generation:
            return
        self._scan_panel.research_status.setText(
            "" if pages else "Sonuç bulunamadı veya web servisi yanıt vermedi."
        )
        if self._hud_cam_stack.currentWidget() not in (
            self._scan_panel, getattr(self, "_book_panel", None)
        ):
            return
        if not hasattr(self, "_book_panel"):
            from gui.book_panel import BookPanel

            self._book_panel = BookPanel(self._hud_cam_stack)
            self._book_panel.back_requested.connect(
                lambda: self._hud_cam_stack.setCurrentWidget(self._scan_panel)
            )
            self._book_panel.gestures_changed.connect(self._set_book_gestures)
            self._hud_cam_stack.addWidget(self._book_panel)
        self._book_panel.gestures.setChecked(False)
        self._book_panel.show_pages(subject, pages)
        self._hud_cam_stack.setCurrentWidget(self._book_panel)

    def _stop_gestures_outside_book(self, _index):
        book = getattr(self, "_book_panel", None)
        if book is not None and self._hud_cam_stack.currentWidget() is not book:
            book.gestures.setChecked(False)

    def _set_book_gestures(self, enabled):
        self._gesture_generation += 1
        if not enabled:
            self._gesture_stop.set()
            self._book_panel.status.clear()
            return
        if self._gesture_thread is not None and self._gesture_thread.is_alive():
            self._book_panel.gestures.setChecked(False)
            self._book_panel.status.setText("Kamera kapanıyor. Bir an sonra tekrar dene.")
            return
        generation = self._gesture_generation
        self._gesture_stop = threading.Event()
        self._book_panel.status.setText("Kamera açık · Elini sola kaydır: ileri, sağa kaydır: geri.")
        self._gesture_thread = threading.Thread(
            target=self._book_gesture_loop, args=(generation, self._gesture_stop),
            daemon=True, name="friday-book-gestures",
        )
        try:
            self._gesture_thread.start()
        except RuntimeError:
            self._gesture_finished(generation, "Kamera başlatılamadı.")

    def _book_gesture_loop(self, generation, stop):
        camera = None
        error = ""
        try:
            import cv2
            from actions.screen_processor import _cv2_backend, _get_camera_index
            from core.page_gesture import PageSwipe

            camera = cv2.VideoCapture(_get_camera_index(), _cv2_backend())
            if not camera.isOpened():
                raise RuntimeError("camera unavailable")
            detector = PageSwipe()
            while not stop.wait(.05):
                ok, frame = camera.read()
                if not ok:
                    raise RuntimeError("no frame")
                direction = detector.feed(frame)
                if direction and not stop.is_set():
                    self._page_gesture_sig.emit(generation, direction)
        except Exception:
            error = "El hareketi için kamera açılamadı. Kamera iznini kontrol et."
        finally:
            if camera is not None:
                camera.release()
            self._gesture_finished_sig.emit(generation, error)

    def _turn_book_by_gesture(self, generation, direction):
        if generation == self._gesture_generation and self._book_panel.gestures.isChecked():
            self._book_panel.turn(direction)

    def _gesture_finished(self, generation, error):
        if generation == self._gesture_generation:
            self._book_panel.gestures.setChecked(False)
            self._book_panel.status.setText(error)

    # --- Video in the HUD area ---------------------------------------------
    #
    # Everything below runs on the Qt thread. Plugins and the assistant reach it
    # through the signals above, the same way every other panel is driven, so a
    # background thread never touches a widget.
    def _init_video_players(self) -> None:
        self._video_item = QGraphicsVideoItem()
        self._video_scene.addItem(self._video_item)

        self._video_audio = QAudioOutput()
        self._video_audio.setMuted(True)
        self._video_player = QMediaPlayer()
        self._video_player.setVideoOutput(self._video_item)
        # Keep the picture filling the view as the window is resized.
        self._video_item.nativeSizeChanged.connect(self._fit_video)
        self._video_player.setAudioOutput(self._video_audio)
        self._video_player.errorOccurred.connect(self._on_video_error)
        # Where the video is, kept on the Qt thread so video_state() can be
        # read from any thread without touching the player.
        self._video_player.positionChanged.connect(self._on_video_position)
        self._video_player.durationChanged.connect(self._on_video_duration)
        self._video_player.playbackStateChanged.connect(self._on_video_playback)

        # A SECOND player, for sound that arrives separately.
        #
        # YouTube no longer serves a single stream carrying both picture and
        # sound — not for new uploads and not for old ones; checked against
        # three videos including the oldest on the site, and every one of
        # them offered zero combined formats. Picture and sound are two
        # URLs, so they are two players, started together and nudged back
        # into line by the timer below.
        #
        # A local file or a direct video URL still uses the first player
        # alone: one stream, one player, nothing to synchronise.
        self._video_sound = QMediaPlayer()
        self._video_sound_out = QAudioOutput()
        self._video_sound_out.setMuted(True)
        self._video_sound.setAudioOutput(self._video_sound_out)

        self._video_sync = QTimer(self)
        self._video_sync.setInterval(1000)
        self._video_sync.timeout.connect(self._sync_video_sound)

    def _on_video_open(self, source: str, title: str, muted: bool,
                       audio_source: str = "") -> None:
        if not HAVE_VIDEO:
            self._log.append_log("SYS: Video playback is not available in this Qt "
                           "install.")
            return
        if self._video_player is None:
            self._init_video_players()
        # A video and the live camera cannot share the centre of the HUD.
        self._cam_stop.set()

        # A video's title is in its own language; left as written (see _show_content).
        self._video_title.setText(f"▶  {(title[:44] if title else 'VİDEO')}")
        self._video_split = bool(audio_source)
        self._video_kind = "video"
        self._video_pos_ms = self._video_dur_ms = 0
        self._video_paused = False
        # A picture may be on the surface; the two share it and only one can
        # be visible.
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())
        if self._video_item is not None:
            self._video_item.setVisible(True)
        self._video_mute_btn.setVisible(True)
        self._set_video_muted(bool(muted))

        url = (QUrl.fromLocalFile(source) if Path(source).exists()
               else QUrl(source))
        self._video_player.setSource(url)
        if self._video_split:
            self._video_sound.setSource(QUrl(audio_source))
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        # Re-run now that the video counts as playing: _set_video_muted ran
        # before this line and saw no video, so its mic check was a no-op.
        self._sync_mic_for_video()
        self._video_player.play()
        if self._video_split:
            self._video_sound.play()
            self._video_sync.start()

    def _on_image_open(self, path: str, title: str) -> None:
        """Put a still picture where the avatar sits.

        It shares the video's surface rather than adding a fourth page to the
        stack, for the reason the video shared the camera's: something takes
        the centre of the HUD for a while and then gives it back, and one
        mechanism for that cannot contradict itself. The close button, the
        stop command and the camera interlock all work on a picture already,
        because they were never about video.
        """
        pixmap = QPixmap(path)
        if pixmap.isNull():
            self._log.append_log(
                f"SYS: '{Path(path).name}' could not be shown — this Qt build "
                f"does not read that image format."
            )
            return

        self._cam_stop.set()            # the camera cannot share the centre
        if self._video_sync:
            self._video_sync.stop()
        for p in (self._video_player, self._video_sound):
            if p:
                p.stop()
                p.setSource(QUrl())
        self._video_split = False
        self._video_kind = "image"
        # Silence first: a video whose sound was on has the microphone closed,
        # and the picture replacing it must hand the microphone back.
        self._set_video_muted(True)
        self._video_mute_btn.setVisible(False)

        if self._video_item is not None:
            self._video_item.setVisible(False)
        self._image_item.setPixmap(pixmap)
        self._image_item.setVisible(True)
        self._video_title.setText(f"◧  {(title[:44] if title else 'GÖRSEL')}")
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        self._sync_mic_for_video()
        self._fit_video()

    def _fit_video(self, *_a) -> None:
        """Size whatever is on the surface to the panel, keeping its shape."""
        if not self._video_widget:
            return
        try:
            showing_image = self._image_item.isVisible()
            item = self._image_item if showing_image else self._video_item
            if item is None:
                return
            native = (QSizeF(self._image_item.pixmap().size()) if showing_image
                      else self._video_item.nativeSize())
            if native.isEmpty():
                return
            view = self._video_widget.viewport().size()
            scale = min(view.width() / native.width(),
                        view.height() / native.height())
            if showing_image:
                # A pixmap item has no setSize, so it is scaled instead — and
                # capped, because a thumbnail blown up to fill the panel looks
                # broken rather than large.
                item.setScale(min(scale, 2.0))
            else:
                item.setSize(QSizeF(native.width() * scale,
                                    native.height() * scale))
            self._video_scene.setSceneRect(item.sceneBoundingRect())
            self._video_widget.centerOn(item)
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)

    def _on_video_close(self) -> None:
        if self._video_sync:
            self._video_sync.stop()
        for p in (self._video_player, self._video_sound):
            if p:
                p.stop()
                p.setSource(QUrl())
        self._video_split = False
        self._video_on = False
        self._video_kind = ""
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())   # a full-resolution photo is MB
        if self._video_item is not None:
            self._video_item.setVisible(True)
        self._video_mute_btn.setVisible(True)
        self._hud_cam_stack.setCurrentIndex(0)
        self._sync_mic_for_video()      # gives the microphone back

    def _set_video_muted(self, muted: bool) -> None:
        """Silence whichever output is carrying the sound for this video."""
        muted = bool(muted)
        if self._video_audio:
            # When the sound is a separate stream this player has none, but
            # muting it too costs nothing and keeps the two paths identical.
            self._video_audio.setMuted(muted)
        if self._video_sound_out:
            self._video_sound_out.setMuted(muted)
        self._sync_video_mute_btn()
        self._sync_mic_for_video()

    def _on_video_mute(self, muted: bool) -> None:
        self._set_video_muted(muted)

    def _sync_mic_for_video(self) -> None:
        """Close the microphone while the video is making sound.

        FRIDAY subtracts its OWN output from the microphone — that is what
        core/echo.py does — but a video plays through a different output
        entirely, so the guard has never heard of it and the assistant answers
        the film. There is no arrangement in which an open microphone and a
        loudspeaker in the same room do not do that.

        So the microphone closes for exactly as long as the sound is on, and
        opens again by itself the moment it goes off or the video is closed.
        Only if FRIDAY closed it: a microphone the user muted themselves stays
        muted, and pressing the mute key during a video hands the decision back
        to them for good.
        """
        sound_on = bool(self._video_on and self._video_sound_out
                        and not self._video_sound_out.isMuted())
        if sound_on and not self._muted:
            self._video_auto_muted = True
            self._set_muted(True, "Videonun sesi açık olduğu için mikrofon sessize alındı. "
                                  "Konuşmak için videoyu durdurun veya F4'e basın. Yazılı komut kullanabilirsiniz.")
        elif not sound_on and self._video_auto_muted:
            self._video_auto_muted = False
            self._set_muted(False, "Videonun sesi artık kapalı.")

    def _sync_video_sound(self) -> None:
        """Keep the separate soundtrack in step with the picture.

        Two players started at the same moment do not stay together: they buffer
        independently, and measured on a real stream they were about half a
        second apart after nine seconds. So the sound is nudged back to the
        picture whenever it drifts far enough to hear — and only then, because
        correcting a smaller gap is itself audible.
        """
        if not (self._video_split and self._video_sound and self._video_player):
            return
        try:
            if self._video_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                return
            drift = self._video_sound.position() - self._video_player.position()
            if abs(drift) > 300:
                self._video_sound.setPosition(self._video_player.position())
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)

    def _sync_video_mute_btn(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        muted = bool(out and out.isMuted())
        self._video_mute_btn.setText("🔇  SES KAPALI" if muted else "🔊  SES AÇIK")

    def _toggle_video_mute(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        if out:
            self._set_video_muted(not out.isMuted())

    def _on_video_error(self, *_a) -> None:
        err = ""
        try:
            err = self._video_player.errorString()
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        self._log.append_log(f"SYS: The video could not be played{(' — ' + err) if err else ''}.")
        self._on_video_close()

    def stop_video(self) -> None:
        self._video_close_sig.emit()

    def video_is_playing(self) -> bool:
        return bool(self._video_on)

    # ── position and pause, asked for by voice ───────────────────────────────
    # "Skip ahead 30 seconds", "go to 1:20", "pause it": the player knows exactly
    # where it is, so these are exact — unlike a seek sent as arrow keys to some
    # other application.

    def _on_video_position(self, ms: int) -> None:
        self._video_pos_ms = int(ms)

    def _on_video_duration(self, ms: int) -> None:
        self._video_dur_ms = int(ms)

    def _on_video_playback(self, state) -> None:
        self._video_paused = state == QMediaPlayer.PlaybackState.PausedState

    def _on_video_seek(self, seconds: float, relative: bool) -> None:
        p = self._video_player
        if not (HAVE_VIDEO and p and self._video_on and getattr(self, "_video_kind", "") == "video"):
            return
        target = p.position() + seconds * 1000 if relative else seconds * 1000
        duration = p.duration()
        if duration > 0:
            target = min(target, max(0, duration - 500))
        target = int(max(0, target))
        p.setPosition(target)
        if self._video_split and self._video_sound:
            self._video_sound.setPosition(target)
        self._video_pos_ms = target

    def _on_video_pause(self, paused: bool) -> None:
        if not (HAVE_VIDEO and self._video_player and self._video_on
                and getattr(self, "_video_kind", "") == "video"):
            return
        players = [self._video_player] + ([self._video_sound] if self._video_split and self._video_sound else [])
        for player in players:
            player.pause() if paused else player.play()
        if self._video_split and self._video_sync:
            if paused:
                self._video_sync.stop()
            else:
                self._video_sync.start()

    def video_state(self) -> dict:
        """What is on the display: kind ('video' | 'image' | ''), position and
        duration in seconds, paused. Safe to read from any thread."""
        kind = getattr(self, "_video_kind", "") if self._video_on else ""
        return {"kind": kind,
                "position": getattr(self, "_video_pos_ms", 0) / 1000.0,
                "duration": getattr(self, "_video_dur_ms", 0) / 1000.0,
                "paused": bool(getattr(self, "_video_paused", False))}

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_friday_icon(out_path: Path) -> bool:
        """
        Render a FRIDAY arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )

            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── bright glow soft blur applied before core ─────────────────
            # (draw a slightly larger cyan circle on a separate layer)
            glow_layer = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            gd = PIL.ImageDraw.Draw(glow_layer)
            Rc = int(R * 0.13)
            gd.ellipse([cx-Rc*2, cy-Rc*2, cx+Rc*2, cy+Rc*2],
                       fill=(*CYAN, 110))
            glow_layer = glow_layer.filter(PIL.ImageFilter.GaussianBlur(S // 14))
            img = PIL.Image.alpha_composite(img, glow_layer)
            d   = PIL.ImageDraw.Draw(img)

            # ── core dot ──────────────────────────────────────────────────
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "FRIDAY AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError as _swallowed_exc:
            _swallowed(_swallowed_exc)

        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "FRIDAY AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _refresh_shortcut_icon(self) -> None:
        """Once, on Windows: a FRIDAY.lnk made before the icon was renamed still points at the old
        file name, so it is pointed at config/friday.ico again (nothing else about it changes)."""
        if platform.system() != "Windows":
            return
        try:
            from core.identity import data_home
            done = data_home() / "shortcut_icon_friday"
            lnk = self._get_desktop_dir() / "FRIDAY.lnk"
            ico = Path(__file__).resolve().parent.parent / "config" / "friday.ico"
            if done.exists() or not lnk.exists() or not ico.exists():
                return
            script = Path(__file__).resolve().parent.parent / "main.py"
            pythonw = Path(sys.executable).parent / "pythonw.exe"
            target = str(pythonw if pythonw.exists() else sys.executable)
            self._create_lnk_windows(str(lnk), target, str(script), str(script.parent), str(ico))
            done.parent.mkdir(parents=True, exist_ok=True)
            done.write_text("1", encoding="utf-8")
        except Exception as exc:
            print(f"[FRIDAY] shortcut icon: {exc}")

    def _ask_tool_approval(self, report, decided):
        """A learned tool waits: the person decides here, with a click."""
        try:
            from gui.tool_approval import ask
            self.raise_()
            self.activateWindow()
            approved = ask(self, report)
        except Exception as exc:
            print(f"[FRIDAY] tool approval dialog: {exc}")
            approved = False
        try:
            decided(bool(approved))
        except Exception as exc:
            print(f"[FRIDAY] tool approval: {exc}")

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent.parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()

        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent.parent / "config" / "friday.ico"
        if not ico_path.exists():
            self._build_friday_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "FRIDAY.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "FRIDAY.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "FRIDAY"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>FRIDAY</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.friday.assistant</string>\n'
                    '  <key>CFBundleName</key><string>FRIDAY</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception as _swallowed_exc:
                    _swallowed(_swallowed_exc)  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "FRIDAY.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=FRIDAY\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _place_setup_overlay(self):
        """Centre the first-run panel. Also on show: a window that opens at its
        saved size gets no resize after it becomes visible, and the panel was
        left wherever the still-unsized window put it — the top-left corner."""
        ov = self._overlay
        if ov is None or ov.isHidden():
            return
        cw = self.centralWidget()
        ow, oh = 460, 440
        ov.setGeometry(max(0, (cw.width() - ow) // 2), max(0, (cw.height() - oh) // 2), ow, oh)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._place_setup_overlay)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_side_columns()
        cw = self.centralWidget()
        self._place_setup_overlay()
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._customize_overlay and self._customize_overlay.isVisible():
            ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
            self._customize_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - self._right_inset() - pw - 22,
            cw.height() - ph - self._DOCK_H - 44,
            pw, ph,
        )
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()
        if hasattr(self, '_ctrl_drawer') and self._ctrl_drawer.isVisible():
            self._position_ctrl_drawer()
        self._fit_video()

    def _update_metrics(self):
        snap = _metrics.snapshot()
        self._last_metrics_snapshot = snap
        cc = getattr(self, "_control_center", None)
        if cc is not None and cc.isVisible():
            cc.set_system_metrics(snap)

        cpu, mem = snap["cpu"], snap["mem"]
        self._g_cpu.set_value(cpu, f"{cpu:.0f}%")
        self._g_mem.set_value(mem, f"{mem:.0f}%")

        gpu = snap["gpu"]
        if gpu >= 0:
            self._g_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._g_gpu.set_value(0, "N/A")

        tmp = snap["tmp"]
        if tmp >= 0:
            self._g_tmp.set_value(min(100.0, tmp), f"{tmp:.0f}°")
        else:
            self._g_tmp.set_value(0, "N/A")

        # NET in MB/s: the graph scales itself, the panel header carries the figure
        net = snap["net"]
        self._net_spark.push(net)
        rate = f"{net * 1024:.0f} KB/s" if net < 1.0 else f"{net:.1f} MB/s"
        self._net_panel.set_code(rate)
        self._row_net.set_value(rate)

        try:
            elapsed = time.time() - psutil.boot_time()
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._row_uptime.set_value(f"{h:02d}:{m:02d}", "GREEN")
        except Exception:
            self._row_uptime.set_value("--:--", "GREEN")

        try:
            self._row_proc.set_value(str(len(psutil.pids())))
        except Exception:
            self._row_proc.set_value("--")

    def _build_header(self) -> QWidget:
        """The top of the screen holds one thing: a glass pill in the middle saying
        what FRIDAY is doing. No greeting, clock or date. The mark and every section
        live in the rail on the left."""
        w = HeaderBar()
        w.setFixedHeight(76)
        self._header = w
        grid = QGridLayout(w)
        grid.setContentsMargins(130, 18, 28, 6)

        self._title_lbl = QLabel("FRIDAY")                 # kept for code that renames the assistant
        self._title_lbl.hide()

        island = QFrame(w)
        island.setObjectName("statusIsland")
        island.setStyleSheet(f"QFrame#statusIsland {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
                             f" border-radius: 24px; }}")
        lay = QHBoxLayout(island)
        lay.setContentsMargins(8, 6, 8, 6)
        self._state_chip = StateChip(island)
        lay.addWidget(self._state_chip)

        self._drawer_btn = QPushButton("AYARLAR")                # kept hidden: settings live in the rail
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.clicked.connect(self._open_settings_page)
        self._drawer_btn.hide()

        grid.addWidget(island, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        return w

    def _build_update_button(self):
        self._update_btn = QPushButton("GÜNCELLE")
        self._update_btn.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1))
        self._update_btn.setMinimumHeight(32)
        self._update_btn.setStyleSheet(
            f"QPushButton {{ color: {C.WHITE}; background: {C.BG}; "
            f"border: 1px solid {C.PRI_DIM}; border-radius: 6px; padding: 0 12px; }}"
            f"QPushButton:hover {{ border-color: {C.WHITE}; }}"
            f"QPushButton:disabled {{ color: {C.PRI_DIM}; }}")
        self._update_btn.setToolTip("GitHub’ı kontrol et ve mevcut dalı güncelle")
        self._update_btn.clicked.connect(self._start_update)
        self._update_btn.setEnabled(not (getattr(self, "_updating", False)
                                         or getattr(self, "_restart_requested", False)
                                         or (getattr(self, "_update_restart_pending", False)
                                             and not getattr(self, "_retry_update_restart", False))))
        return self._update_btn

    def _start_update(self):
        if getattr(self, "_restart_requested", False) or getattr(self, "_restart_in_progress", False):
            return
        if getattr(self, "_retry_update_restart", False):
            self._restart_after_update()
            return
        if getattr(self, "_updating", False) or getattr(self, "_update_restart_pending", False):
            return
        self._updating = True
        if hasattr(self, "_update_btn"):
            self._update_btn.setEnabled(False)
            self._update_btn.setText("KONTROL…")
        self._run_update_worker(self._update_work)

    def _update_work(self, approve_run=None, sha=""):
        """Worker thread. With approve_run: approve that signing run first (the owner
        said yes in _ask_release_approval), wait for the signature, then update."""
        from core import release_approval as ra
        from core.app_updater import SignaturePending, update
        emit = self._update_progress_sig.emit
        try:
            if approve_run:
                emit("Sürüm onaylanıyor…")
                ra.approve(approve_run)
                ra.wait_signed(sha, progress=emit)
            try:
                changed, message = self._update_when_published(update, emit, ra) if approve_run \
                    else update(progress=emit)
            except SignaturePending as pend:
                info = ra.pending(pend.sha, pend.current)
                if info["state"] in ("running", "done"):  # approved (and maybe signed): wait for it
                    ra.wait_signed(pend.sha, progress=emit)
                    changed, message = self._update_when_published(update, emit, ra)
                elif info["state"] == "waiting" and not approve_run:
                    self._update_approval_sig.emit({"sha": pend.sha, "current": pend.current, **info})
                    return
                else:
                    raise ra.ApprovalError(str(pend) + (f" {info.get('url', '')}" if info.get("url") else ""))
            self._update_done_sig.emit(changed, message)
        except Exception as exc:
            self._update_done_sig.emit(False, f"Güncelleme uygulanamadı: {exc}")

    @staticmethod
    def _update_when_published(update, emit, ra, tries: int = 12, pause: float = 5.0):
        """The signing run has finished; GitHub publishes its files a few seconds
        later. Try again for up to a minute before giving up."""
        from core.app_updater import SignaturePending
        for i in range(tries):
            try:
                return update(progress=emit)
            except SignaturePending:
                if i == tries - 1:
                    raise ra.ApprovalError("Sürüm imzalandı ama dosyaları GitHub'da henüz görünmüyor; "
                                           "bir dakika sonra GÜNCELLE'ye yeniden bas.") from None
                emit("İmzalı sürüm yayımlanıyor…")
                time.sleep(pause)

    def _run_update_worker(self, fn, *args):
        def work():
            fn(*args)
        # Non-daemon: an ordinary window close must not interrupt a file transaction.
        self._update_worker = threading.Thread(target=work, name="friday-update", daemon=False)
        try:
            self._update_worker.start()
        except RuntimeError as exc:
            self._update_worker = None
            self._update_done(False, f"Güncelleme başlatılamadı: {exc}")

    def _ask_release_approval(self, info):
        """Qt thread. Show what would be approved; approve only on the owner's yes."""
        from PyQt6.QtWidgets import QInputDialog, QLineEdit, QMessageBox
        from core import release_approval as ra
        sha = str(info.get("sha") or "")
        changes = info.get("changes") or []
        listing = "\n".join("• " + c for c in changes[-15:]) or "(değişiklik listesi alınamadı)"
        box = QMessageBox(self)
        box.setWindowTitle("FRIDAY · yeni sürümü onayla")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Yeni sürüm {sha[:8]} imzalanmak için senin onayını bekliyor.\n\n"
                    f"Gelecek değişiklikler:\n{listing}\n\n"
                    "Onaylarsan GitHub sürümü imzalar, FRIDAY imzayı doğrular ve kurar.")
        yes = box.addButton("Onayla ve güncelle", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Vazgeç", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            self._update_done(False, "Güncelleme onaylanmadı; mevcut sürüm korunuyor.")
            return
        if not ra.token():
            value, ok = QInputDialog.getText(
                self, "GitHub onay anahtarı",
                "Bir kez gerekli. Yalnız sürüm onaylayabilen bir anahtar oluştur ve buraya yapıştır:\n\n"
                + ra.TOKEN_HELP, QLineEdit.EchoMode.Password)
            if not ok or not value.strip():
                self._update_done(False, "Onay anahtarı girilmedi; güncelleme yapılmadı.")
                return
            try:
                ra.save_token(value)
            except Exception as exc:
                self._update_done(False, f"Anahtar kaydedilemedi: {exc}")
                return
        self._updating = True
        if hasattr(self, "_update_btn"):
            self._update_btn.setEnabled(False)
            self._update_btn.setText("ONAYLANIYOR…")
        self._run_update_worker(self._update_work, info.get("run_id"), sha)

    def _update_progress(self, message):
        if hasattr(self, "_update_btn"):
            self._update_btn.setText(message if message.startswith("İndiriliyor · ") else "GÜNCELLENİYOR…")
            self._update_btn.setToolTip(message)
        self._log.append_log(f"SYS: {message}")

    def _update_done(self, changed, message):
        # Lock out remote and local update requests throughout the delayed restart.
        self._update_restart_pending = bool(changed)
        self._updating = False
        if hasattr(self, "_update_btn"):
            self._update_btn.setEnabled(not changed)
            self._update_btn.setText("YENİDEN AÇ" if changed else "GÜNCELLE")
            self._update_btn.setToolTip(message)
        self._log.append_log(f"SYS: {message}")
        if changed:
            if hasattr(self, "_update_btn"):
                self._update_btn.setText("YENİDEN BAŞLATILIYOR…")
            QTimer.singleShot(1500, self._restart_after_update)
            return
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.information(self, "FRIDAY Güncelleme", message)

    def _restart_after_update(self):
        """An update restarts FRIDAY automatically, after its process exits.

        A supervised launch uses exit code 75; a normal launch uses a
        separate helper. Never close the current GUI if the helper cannot
        start, so users can still see the error and restart manually.
        """
        if (getattr(self, "_restart_requested", False) or getattr(self, "_restart_in_progress", False)
                or getattr(self, "_updating", False)):
            return
        self._restart_in_progress = True
        try:
            from core.restart_manager import schedule_restart
            project = Path(__file__).resolve().parents[1]
            self._retry_update_restart = False
            self._update_restart_pending = True
            if hasattr(self, "_update_btn"):
                self._update_btn.setEnabled(False)
                self._update_btn.setText("YENİDEN BAŞLATILIYOR…")
            schedule_restart(project, os.getpid(), executable=sys.executable)
            self._restart_requested = True
            QApplication.instance().quit()
        except Exception as exc:
            self._restart_requested = False
            self._retry_update_restart = True
            if hasattr(self, "_update_btn"):
                self._update_btn.setEnabled(True)
                self._update_btn.setText("YENİDEN AÇ")
                self._update_btn.setToolTip("Güncelleme kuruldu. Yeniden başlatmayı tekrar dene.")
            self._log.append_log(
                f"SYS: Otomatik yeniden başlatma başarısız: {exc}. "
                "FRIDAY'ı kapatıp tekrar açın."
            )
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "FRIDAY Yeniden Başlatma",
                "Güncelleme uygulandı ancak otomatik yeniden başlatılamadı. "
                "Lütfen FRIDAY'ı kapatıp tekrar açın.\n\n" + str(exc)
            )
        finally:
            self._restart_in_progress = False

    def _tick_clock(self):
        """No clock on screen any more; the timer is kept for code that hangs off it."""

    @staticmethod
    def _wordmark(display: str) -> str:
        return "FRIDAY"

    @staticmethod
    def _subtitle(display: str) -> str:
        return "Kişisel yapay zekâ asistanı"

    # ── Gece Moru layout: the core alone in the middle, every section as an
    # icon-only button in one bar above the command deck. No side columns, no
    # captions — the names live in the buttons' tooltips.
    _BAR_H, _BAR_BTN = 58, 42


    def _build_rose_navigation(self, central):
        """Puts every button in the dock: Ana, Sohbet, Sistem, Ağ, Dünya, Holo on the
        left; microphone, stop, controls, Satranç, Denetim, Ayarlar on the right. The
        two groups get the same fixed width so the command line is exactly centred."""
        row, s = self._dock_row, self._BAR_BTN
        dock = self._dock

        def icon(kind, tip, fn, colour=None):
            b = IconButton(kind, s, '', colour)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            if fn:
                b.clicked.connect(fn)
            return b

        self._rose_home_btn = icon('home', 'Ana ekran — açık olan her şeyi kapatır', self.close_all)
        self._audit_btn = icon('shield', 'Sistem denetimi — FRIDAY her özelliği dener',
                               self._rail_toggle('audit', lambda: self._open_audit_page(run=True)), 'ACC')
        self._rose_settings_btn = icon('gear', 'Tercihler', self._toggle_settings_page)
        self._rose_nav = []
        for attr, tip in [('_chat_btn', 'Konuşmalar'), ('_sys_btn', 'Sistem kartı'), ('_cc_btn', 'Bağlantılar'),
                          ('_earth_btn', 'Dünya'), ('_holo_btn', 'Holo masa'), ('_chess_btn', 'Satranç')]:
            button = getattr(self, attr)
            button._compact = True
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self._rose_nav.append((button, tip))
        self._nav_extras = [self._audit_btn, self._rose_settings_btn]   # the UI tour presses these too

        def group(buttons, align):
            box = QWidget(dock)
            box.setStyleSheet("background: transparent;")
            lay = QHBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
            if align == "right":
                lay.addStretch(1)
            for b in buttons:
                b.setParent(box)
                lay.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            if align == "left":
                lay.addStretch(1)
            return box

        left = group([self._rose_home_btn, self._chat_btn, self._sys_btn, self._cc_btn,
                      self._earth_btn, self._holo_btn], "right")
        right = group([self._mute_btn, self._interrupt_btn, self._ctrl_btn, self._chess_btn,
                       self._audit_btn, self._rose_settings_btn], "left")
        side = 50 + 5 * s + 5 * 6                        # the wider group (it has the round mic)
        for g in (left, right):
            g.setFixedWidth(side)
        self._dock_groups = (left, right)
        row.addWidget(left)
        row.addWidget(DockDivider())
        row.addWidget(self._build_input_row(), stretch=1)
        row.addWidget(DockDivider())
        row.addWidget(right)
        self._dock_side_w = side
        self._dock_compact = None

    def _size_dock_buttons(self, compact: bool) -> None:
        """A narrow window gets smaller dock buttons, so the command line keeps its room."""
        groups = getattr(self, '_dock_groups', None)
        if not groups or compact == self._dock_compact:
            return
        self._dock_compact = compact
        s, mic, gap = (34, 42, 4) if compact else (self._BAR_BTN, 50, 6)
        for g in groups:
            g.layout().setSpacing(gap)
            for b in g.findChildren(IconButton):
                b.setFixedSize(mic if b is self._mute_btn else s, mic if b is self._mute_btn else s)
        side = mic + 5 * s + 5 * gap
        for g in groups:
            g.setFixedWidth(side)
        self._dock_side_w = side

    # ── Leaving: the orb drains into a point and the window fades out ────────
    def closeEvent(self, event):                  # noqa: N802 - Qt naming
        app = QApplication.instance()
        quick = (getattr(self, "_farewell_done", False) or not self.isVisible()
                 or (app is not None and app.platformName() in ("offscreen", "minimal")))
        if quick:
            super().closeEvent(event)
            return
        event.ignore()
        if getattr(self, "_farewell", None) is not None:
            return
        try:
            self.hud._reactor.collapse()
            self.hud._reactor.dying = True
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        from PyQt6.QtCore import QPropertyAnimation, QEasingCurve
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(650)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)

        def done():
            self._farewell_done = True
            self.close()
        anim.finished.connect(done)
        self._farewell = anim
        anim.start()

    # ── Closing, the same way everywhere ─────────────────────────────────────
    # Whatever is open closes three ways: its own ✕/GERİ, the button that
    # opened it pressed again, or Esc (top-most first). The home button closes
    # everything. Pages close through their own back signal, so a page that
    # has something to stop (Holo Masa's camera) stops it.
    def _page_open(self, *attrs) -> bool:
        cur = self._hud_cam_stack.currentWidget()
        return any(cur is not None and cur is getattr(self, a, None) for a in attrs)

    def _rail_toggle(self, key, opener):
        def run(*_args):
            cur = self._hud_cam_stack.currentWidget()
            if (getattr(self, "_rail_open_key", None) == key and cur is not self.hud
                    and cur is getattr(self, "_rail_open_page", None)):
                self._rail_open_key = None
                self.close_top()
                return
            opener()
            self._rail_open_key = key
            self._rail_open_page = self._hud_cam_stack.currentWidget()
        return run

    def _toggle_settings_page(self):
        page = getattr(self, "_settings_page", None)
        if page is not None and page.isVisible():
            page.close()
        else:
            self._open_settings_page()

    def open_things(self) -> list:
        """What is open now, top-most first: [(name, close)]."""
        out = []
        page = getattr(self, "_settings_page", None)
        if page is not None and page.isVisible():
            out.append(("Tercihler", page.close))
        confirm = getattr(self, "_confirm_overlay", None)
        if confirm is not None and confirm.isVisible():
            out.append(("Onay şeridi", lambda: confirm.answered.emit(False)))   # Esc = İptal, never Onayla
        central = self.centralWidget()
        for ov in reversed(central.children() if central is not None else []):   # later children lie on top
            kind = type(ov).__name__
            if (isinstance(ov, QWidget) and kind.endswith("Overlay") and kind != "SetupOverlay"
                    and ov.isVisible()):
                out.append((kind, ov.close))
        debate = getattr(self, "_debate", None)
        if debate is not None and not debate.isHidden():
            out.append(("Tartışma odası", lambda: self._debate_command("close", {})))
        ar = getattr(self, "_ar", None)
        if ar is not None and not ar.isHidden():
            out.append(("AR HUD", ar.close_view))
        if getattr(self, "_video_on", False) or getattr(self, "_video_kind", ""):
            out.append(("Video / resim", self._on_video_close))
        quiz = getattr(self, "_quiz_panel", None)
        if quiz is not None and quiz.isVisible():
            out.append(("Soru paneli", self._hide_quiz))
        content = getattr(self, "_content_panel", None)
        if content is not None and content.isVisible():
            out.append(("İçerik paneli", content.hide))
        cur = self._hud_cam_stack.currentWidget()
        if cur is not None and cur is not self.hud:
            def back(cur=cur):
                signal = getattr(cur, "back_requested", None)
                if signal is not None:
                    signal.emit()
                if self._hud_cam_stack.currentWidget() is cur:
                    self._hud_cam_stack.setCurrentWidget(self.hud)
            out.append((type(cur).__name__, back))
        clip = getattr(self, "_clipboard_panel", None)
        if clip is not None and clip.isVisible():
            out.append(("Pano paneli", clip.hide))
        for name, card in (("Sistem kartı", getattr(self, "_left_panel", None)),
                           ("Konuşmalar", getattr(self, "_right_panel", None))):
            if card is not None and card.isVisible():
                out.append((name, lambda card=card: self._set_card_open(card, False)))
        return out

    def close_top(self) -> str:
        """Close the top-most open thing; returns its name, '' if nothing was open."""
        things = self.open_things()
        if not things:
            return ""
        name, close = things[0]
        try:
            close()
        except Exception as exc:
            self._log.append_log(f"SYS: {name} kapatılamadı: {exc}")
        return name

    def close_all(self) -> list:
        """The home button: close everything, back to the core."""
        closed = []
        for _ in range(16):
            name = self.close_top()
            if not name:
                break
            closed.append(name)
        if self._hud_cam_stack.currentWidget() is not self.hud:
            self._hud_cam_stack.setCurrentWidget(self.hud)
        self._rail_open_key = None
        return closed

    def _escape(self):
        """Esc: while FRIDAY speaks it stops her; otherwise it closes the top-most open thing."""
        if getattr(self, "_conversation_state", "") == "SPEAKING" or not self.open_things():
            self._do_interrupt()
            return
        self.close_top()

    def _open_audit_page(self, run=False):
        if not hasattr(self,'_audit_page'):
            from gui.audit_page import AuditPage
            registry=self.get_plugins
            self._audit_page=AuditPage(self._hud_cam_stack,registry=registry)
            self._audit_page.back_requested.connect(lambda:self._hud_cam_stack.setCurrentWidget(self.hud))
            self._hud_cam_stack.addWidget(self._audit_page)
        self._hud_cam_stack.setCurrentWidget(self._audit_page)
        if run and not (self._audit_page._thread and self._audit_page._thread.is_alive()) and not self._audit_page.results:
            self._audit_page.start()

    def _build_rose_home(self):
        """The home screen is the core itself; nothing else on it."""
        self.hud.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is getattr(self, 'hud', None) and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._fit_side_columns)
        if watched is self.centralWidget() and event.type() == QEvent.Type.Resize:
            self._fit_ar()
        return super().eventFilter(watched, event)

    def _fit_side_columns(self) -> None:
        cw = self.centralWidget()
        if cw is None or not hasattr(self, '_dock'):
            return
        W, H = cw.width(), cw.height()
        m = 18
        self._header.layout().setContentsMargins(28, 18, 28, 6)      # status pill centred on the window
        stack = getattr(self, '_hud_cam_stack', None)
        page_open = stack is not None and stack.currentWidget() is not getattr(self, 'hud', None)
        self._size_dock_buttons(W < 1100)
        side = getattr(self, '_dock_side_w', 300)
        dock_w = min(W - 2 * m, max(2 * side + 300, min(1240, int(W * (.96 if W < 1100 else .80)))))
        dock_y = H - self._DOCK_H - 20
        self._dock.setGeometry((W - dock_w) // 2, dock_y, dock_w, self._DOCK_H)   # always dead centre
        top = self._header.height() + 4
        card_w = min(400, max(300, int(W * .27)))
        card_h = max(160, dock_y - 16 - top)                      # cards end above the dock
        right_open = self._right_panel.isVisible()
        left_open = self._left_panel.isVisible()
        self._left_panel.setGeometry(m, top, card_w, card_h)
        self._right_panel.setGeometry(W - card_w - m, top, card_w, card_h)
        area_l = m + (card_w + 18 if left_open else 0)
        area_r = W - m - (card_w + 18 if right_open else 0)
        self._body_lay.setContentsMargins(area_l - m, 0 if not page_open else 4, W - area_r - m,
                                          self._DOCK_H + (46 if not page_open else 30))
        self.hud.rose_dashboard = False
        if hasattr(self, '_net_panel'):
            self._net_panel.setVisible(card_h >= 640)
        for wdg in (self._left_panel, self._right_panel, self._dock):
            wdg.raise_()

    def _set_card_open(self, card: QWidget, opened: bool) -> None:
        if opened:
            other=self._right_panel if card is self._left_panel else self._left_panel
            if other.isVisible():self._set_card_open(other,False)
        card.setVisible(bool(opened))
        btn = {id(self._left_panel): getattr(self, "_sys_btn", None),
               id(self._right_panel): getattr(self, "_chat_btn", None)}.get(id(card))
        if btn is not None and btn.isChecked() != bool(opened):
            btn.setChecked(bool(opened))
        self._fit_side_columns()

    def _right_inset(self) -> int:
        """How much of the right edge the conversation card covers right now."""
        if hasattr(self, "_right_panel") and self._right_panel.isVisible():
            return self._right_panel.width() + self._CARD_GAP
        return 0

    def _refresh_identity_rows(self) -> None:
        """Engine and voice, read from config — on start and whenever they change."""
        try:
            from memory.config_manager import (get_provider_mode, get_voice, get_provider_config,
                                               get_push_to_talk_enabled)
            from gui.voice_status import realtime_mic_permitted
            mode = str(get_provider_mode() or "gemini")
            self._realtime_mode = mode == "realtime"
            self._voice_ptt = bool(get_push_to_talk_enabled())
            self._realtime_mic_permitted = False
            if mode == "realtime":
                engine = "OPENAI REALTIME · BULUT"
                cfg = get_provider_config("openai_realtime")
                voice = str(cfg.get("voice_id") or "marin").upper()
                self._realtime_mic_permitted = realtime_mic_permitted(cfg)
            else:
                engine = "GEMINI LIVE" if mode == "gemini" else f"YEREL {mode.upper()}"
                voice = str(get_voice() or "--").upper()
        except Exception:
            engine, voice = "AYAR OKUNAMADI", "--"
            self._realtime_mic_permitted = False
        self._engine_label = engine
        if hasattr(self, "_row_engine"):
            self._row_engine.set_value(engine, "PRI")
            self._row_voice.set_value(voice)
        self._sync_voice_presentation()
        if hasattr(self, "_mute_btn"):
            self._style_mute_btn()
        self._refresh_status_strip()

    def _voice_presentation(self):
        from gui.voice_status import presentation
        return presentation(self._conversation_state, realtime=self._realtime_mode,
                            mic_permitted=self._realtime_mic_permitted,
                            muted=self._muted, ptt=self._voice_ptt)

    def _sync_voice_presentation(self):
        state, _ = self._voice_presentation()
        if hasattr(self, "hud"):
            self.hud.state = state
            self.hud.speaking = self._conversation_state == "SPEAKING"
            self.hud.update()
        if hasattr(self, "_state_chip"):
            self._state_chip.set_state(state)
        self._refresh_status_strip()

    def _apply_engine_status(self, phase, mode):
        from gui.engine_status import PHASES, MODES
        self._engine_phase = phase if phase in PHASES else "initial"
        self._active_engine_mode = mode if mode in MODES else "unknown"
        self._refresh_status_strip()
        cc = getattr(self, "_control_center", None)
        if cc is not None:
            cc.set_engine_status(self._engine_phase, self._active_engine_mode)

    def _refresh_status_strip(self) -> None:
        if not hasattr(self, "_status_strip"):
            return
        _, mic = self._voice_presentation()
        from gui.engine_status import engine_status
        label, color, _ = engine_status(self._engine_phase, self._active_engine_mode)
        self._status_strip.set_items([
            (f"MOTOR · {label}", color),
            mic,
            (f"PROTOKOL · {APP_PROTOCOL}", "PRI"),
        ])

    def _build_left_panel(self) -> QWidget:
        w = HoloPanel("SİSTEM", "CANLI", pad=14)
        lay = w.body
        lay.setSpacing(12)
        close = IconButton("close", 24)
        close.setToolTip("Kapat")
        close.clicked.connect(lambda: self._set_card_open(w, False))
        w.add_header_widget(close)

        sysp = HoloPanel("DONANIM", "", flat=True)
        grid_w = QWidget()
        grid_w.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setSpacing(10)
        self._g_cpu = RingGauge("CPU")
        self._g_mem = RingGauge("BELLEK")
        self._g_gpu = RingGauge("GPU")
        self._g_tmp = RingGauge("SICAKLIK")
        for i, g in enumerate((self._g_cpu, self._g_mem, self._g_gpu, self._g_tmp)):
            grid.addWidget(g, 0, i)                       # one row of four rings
        sysp.body.addWidget(grid_w)
        lay.addWidget(sysp)

        self._net_panel = HoloPanel("AĞ", "--", flat=True)
        self._net_spark = Sparkline(samples=60, floor=0.25)
        self._net_panel.body.addWidget(self._net_spark)
        lay.addWidget(self._net_panel)

        stp = HoloPanel("DURUM", "", flat=True)
        os_name = {"Windows": "WINDOWS", "Darwin": "MACOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        self._row_uptime = DataRow("ÇALIŞMA SÜRESİ", "--:--", "GREEN")
        self._row_proc = DataRow("SÜREÇLER", "--")
        self._row_net = DataRow("AĞ", "--")
        self._row_os = DataRow("SİSTEM", os_name)
        self._row_engine = DataRow("MOTOR", "--", "PRI")
        self._row_voice = DataRow("SES", "--")
        for row in (self._row_uptime, self._row_proc, self._row_net, self._row_os,
                    self._row_engine, self._row_voice):
            stp.body.addWidget(row)
        lay.addWidget(stp)

        # Background tasks (core/tasks). Read from the engine every two seconds —
        # an in-memory list, no disk — and hidden rows cost nothing to paint.
        self._tasks_panel = HoloPanel("KONUM", "", flat=True)
        rows_box = QWidget()
        rows_box.setStyleSheet("background: transparent;")
        rows_lay = QVBoxLayout(rows_box)
        rows_lay.setContentsMargins(0, 0, 4, 0)
        rows_lay.setSpacing(6)
        self._task_rows = []
        for _ in range(6):
            row = TaskRow()
            row.clicked.connect(self._open_task)
            row.hide()
            rows_lay.addWidget(row)
            self._task_rows.append(row)
        self._tasks_empty = QLabel("Henüz arka plan görevi yok.")
        self._tasks_empty.setFont(px_font(10))
        self._tasks_empty.setWordWrap(True)
        self._tasks_empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        rows_lay.addWidget(self._tasks_empty)
        rows_lay.addStretch()
        # Scrolls rather than grows: the column must fit an 580-pixel-high
        # window, and a task list that pushes the gauges into each other is
        # worse than one that scrolls.
        scroll = QScrollArea()
        scroll.setWidget(rows_box)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        scroll.viewport().setStyleSheet("background: transparent;")
        scroll.setMinimumHeight(24)

        # Routines (core/routines) share the panel, switched from its header: the
        # column has no room for another panel, and both lists answer the same
        # question — what is the assistant doing without being asked.
        from PyQt6.QtWidgets import QStackedWidget
        r_box = QWidget()
        r_box.setStyleSheet("background: transparent;")
        r_lay = QVBoxLayout(r_box)
        r_lay.setContentsMargins(0, 0, 4, 0)
        r_lay.setSpacing(6)
        self._routine_rows = []
        for _ in range(12):
            row = RoutineRow()
            row.clicked.connect(self._open_routine)
            row.toggled.connect(self._toggle_routine)
            row.hide()
            r_lay.addWidget(row)
            self._routine_rows.append(row)
        self._routines_empty = QLabel("Henüz rutin yok. Sesli olarak oluşturabilirsiniz: "
                                      "\"Her hafta içi 08.30’da hava durumunu söyle\".")
        self._routines_empty.setFont(px_font(10))
        self._routines_empty.setWordWrap(True)
        self._routines_empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        r_lay.addWidget(self._routines_empty)
        r_lay.addStretch()
        r_scroll = QScrollArea()
        r_scroll.setWidget(r_box)
        r_scroll.setWidgetResizable(True)
        r_scroll.setFrameShape(QFrame.Shape.NoFrame)
        r_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        r_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        r_scroll.viewport().setStyleSheet("background: transparent;")
        r_scroll.setMinimumHeight(24)

        self._tasks_stack = QStackedWidget()
        self._tasks_stack.setStyleSheet("background: transparent;")
        self._tasks_stack.addWidget(scroll)
        self._tasks_stack.addWidget(r_scroll)
        self._location_panel = LocationPanel()
        self._location_panel.map.setCursor(Qt.CursorShape.PointingHandCursor)
        self._location_panel.map.clicked.connect(self._explore_city_map)
        self._tasks_stack.addWidget(self._location_panel)
        self._tasks_stack.setCurrentIndex(2)
        self._tasks_panel.body.addWidget(self._tasks_stack)

        self._panel_switch = QPushButton("Görevler")
        self._panel_switch.setFixedSize(84, 24)
        self._panel_switch.setFont(px_font(11, QFont.Weight.DemiBold))
        self._panel_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self._panel_switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._panel_switch.setStyleSheet(btn_css("dim", align="center"))
        self._panel_switch.clicked.connect(self._flip_tasks_panel)
        self._tasks_panel.add_header_widget(self._panel_switch)
        lay.addWidget(self._tasks_panel, stretch=1)
        self._tasks_tmr = QTimer(self)
        self._tasks_tmr.timeout.connect(self._refresh_tasks)
        self._tasks_tmr.start(2000)
        self._refresh_identity_rows()
        return w

    def _flip_tasks_panel(self) -> None:
        index = (self._tasks_stack.currentIndex() + 1) % 3
        self._tasks_stack.setCurrentIndex(index)
        self._tasks_panel.set_title(("GÖREVLER", "RUTİNLER", "KONUM")[index])
        self._panel_switch.setText(("Rutinler", "Harita", "Görevler")[index])
        self._tasks_panel.set_code("")
        self._refresh_tasks()

    def _refresh_routines(self) -> None:
        import time as _time
        try:
            from core.routines import desktop
            eng = desktop.engine()
            items = eng.list() if eng else []
        except Exception:
            eng, items = None, []

        def when(r: dict) -> str:
            try:
                text = eng.describe(r)
            except Exception:
                text = ""
            if r["trigger"]["type"] == "time" and r.get("next_ts") and r.get("enabled"):
                text = f"next {_time.strftime('%a %H:%M', _time.localtime(r['next_ts']))} · {text}"
            return text

        def order(r: dict):
            timed = r["trigger"]["type"] == "time"
            return (not r.get("enabled"), timed, float(r.get("next_ts") or 0) if timed else 0.0)

        items.sort(key=order)
        for i, row in enumerate(self._routine_rows):
            r = dict(items[i], _when=when(items[i])) if i < len(items) else None
            row.set_routine(r)
            row.setVisible(r is not None)
        self._routines_empty.setVisible(not items)
        on = sum(1 for r in items if r.get("enabled"))
        self._tasks_panel.set_code(f"{on} ON" if items else "")

    def _toggle_routine(self, rid: str, enabled: bool) -> None:
        try:
            from core.routines import desktop
            eng = desktop.engine()
            if eng is None:
                return
            r = eng.update(rid, enabled=bool(enabled))
            if r.get("builtin") == "briefing":
                # The MORNING BRIEF switch in the drawer tells the same story.
                desktop.mirror_brief_switch(r["enabled"])
                self._update_brief_btn(r["enabled"])
        except Exception as e:
            self._log.append_log(f"SYS: Routine not changed — {e}")
        self._refresh_routines()

    def _open_routine(self, rid: str) -> None:
        import time as _time
        try:
            from core.routines import desktop
            eng = desktop.engine()
            r = eng.get(rid) if eng else None
        except Exception:
            eng, r = None, None
        if not r:
            return
        stamp = lambda ts: _time.strftime("%Y-%m-%d %H:%M", _time.localtime(ts))  # noqa: E731
        lines = [r["name"], "", f"Zaman: {eng.describe(r)}"]
        if r["trigger"]["type"] == "time" and r.get("next_ts") and r.get("enabled"):
            lines.append(f"Sonraki çalışma: {stamp(r['next_ts'])}")
        what = {"say": "Söylüyor", "prompt": "Uyguluyor", "task": "Arka plan görevi"}.get(r["kind"])
        if what and r.get("text"):
            lines.append(f"{what}: {r['text']}")
        for key, value in (r.get("options") or {}).items():
            if isinstance(value, list):
                lines.append(f"{key}:")
                lines += [f"  · {v}" for v in value]
            elif value not in ("", None):
                lines.append(f"{key}: {value}")
        lines.append(f"Durum: {'açık' if r.get('enabled') else 'kapalı'}"
                     f"{' · sessiz saatlerde bekliyor' if r.get('quiet') else ''}"
                     f" · {int(r.get('runs') or 0)} kez çalıştı")
        if r.get("last_run"):
            lines.append(f"Son çalışma: {stamp(r['last_run'])} — {r.get('last_result') or ''}")
        lines += ["", "Sesli komutlarla değiştirebilirsiniz: "
                      "\"Sabah özetini 08.30’a al\", \"hatırlatıcıyı kapat\", "
                      "\"her cuma 17.00’de hatırlat\"."]
        self._show_content("RUTİN", "\n".join(lines)[:4000])

    def _refresh_tasks(self) -> None:
        if getattr(self, "_tasks_stack", None) is not None and self._tasks_stack.currentIndex() == 2:
            return
        if getattr(self, "_tasks_stack", None) is not None and self._tasks_stack.currentIndex() == 1:
            self._refresh_routines()
            return
        try:
            from core.tasks import desktop
            eng = desktop.engine()
            tasks = eng.list(12) if eng else []
        except Exception:
            tasks = []
        active = [t for t in tasks if t["status"] in ("running", "waiting_quota", "queued", "scheduled")]
        shown = (active + [t for t in tasks if t not in active])[:len(self._task_rows)]
        for i, row in enumerate(self._task_rows):
            task = shown[i] if i < len(shown) else None
            row.set_task(task)
            row.setVisible(task is not None)
        self._tasks_empty.setVisible(not shown)
        self._tasks_panel.set_code(f"{len(active)} ACTIVE" if active else "")

    def _open_task(self, tid: str) -> None:
        try:
            from core.tasks import desktop
            eng = desktop.engine()
            t = eng.get(tid) if eng else None
        except Exception:
            t = None
        if not t:
            return
        if t["status"] == "done":
            body = f"{t['title']}\n\n{(t.get('result') or '').strip()}"
            if t.get("report"):
                body += f"\n\n— Full report: {t['report']}"
        else:
            head = (f"{t['title']}\n\n{t['status']} · {t['used']['seconds'] / 60:.1f}/"
                    f"{t['budget']['minutes']} min · {t['used']['rounds']} rounds")
            if t.get("error"):
                head += f"\n{t['error']}"
            lines = [f"· {e['text']}" for e in (t.get("events") or [])[-14:]
                     if e.get("kind") in ("progress", "tool", "note", "state", "finding")]
            body = head + "\n\n" + "\n".join(lines)
        self._show_content("BACKGROUND TASK", body[:4000])

    def _build_right_panel(self) -> QWidget:
        w = HoloPanel("SOHBET", "KAYIT", pad=14)
        close = IconButton("close", 24)
        close.setToolTip("Kapat")
        close.clicked.connect(lambda: self._set_card_open(w, False))
        w.add_header_widget(close)

        self._log = LogWidget()
        w.body.addWidget(self._log, stretch=1)

        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        w.body.addWidget(self._drop_zone)

        self._file_hint = QLabel("Dosya yüklenmedi")
        self._file_hint.setFont(px_font(10))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._file_hint.setWordWrap(True)
        w.body.addWidget(self._file_hint)
        return w

    def _build_dock(self) -> QWidget:
        """The floating command dock, the only bar on screen: six section buttons on the
        left, the command line exactly in the middle, the voice buttons and the rest of
        the sections on the right. Both groups are the same width, so the command
        line sits dead centre. The buttons are made here; _build_rose_navigation
        puts them in their places."""
        dock = DockBar()
        row = QHBoxLayout(dock)
        row.setContentsMargins(12, 9, 12, 9)
        row.setSpacing(8)
        self._dock_row = row
        s = self._BAR_BTN

        self._sys_btn = IconButton("pulse", s)
        self._sys_btn.setCheckable(True)
        self._sys_btn.setToolTip("Sistem kartı")
        self._sys_btn.toggled.connect(lambda on: self._set_card_open(self._left_panel, on))
        self._chat_btn = IconButton("chat", s)
        self._chat_btn.setCheckable(True)
        self._chat_btn.setToolTip("Sohbet kartı")
        self._chat_btn.toggled.connect(lambda on: self._set_card_open(self._right_panel, on))
        self._cc_btn = IconButton("grid", s)
        self._cc_btn.setCheckable(True)
        self._cc_btn.setToolTip("Kontrol Merkezi — sinir ağı ve canlı etkinlik")
        self._cc_btn.clicked.connect(lambda: self._set_control_center(self._cc_btn.isChecked()))
        self._earth_btn = IconButton("globe", s)
        self._earth_btn.setToolTip("Dünya — 3D küre, uydu ve sokak haritası [Ctrl+Shift+O]")
        self._earth_btn.clicked.connect(lambda: self._show_world_map(not self._page_open("_earth_explorer", "_city_explorer")))
        self._holo_btn = IconButton("cube", s)
        self._holo_btn.setToolTip("Holo Masa — el hareketleri, yüzen paneller ve 3D nesneler")
        self._holo_btn.clicked.connect(lambda: self._holo_desk_command(
            {"params": {"mode": "close" if self._page_open("_holo_desk") else "open"}}))
        self._chess_btn = IconButton("knight", s)
        self._chess_btn.setCheckable(True)
        self._chess_btn.setToolTip("Satranç — asistanla oyna")
        self._chess_btn.clicked.connect(lambda: self._set_chess(self._chess_btn.isChecked()))

        self._mute_btn = IconButton("mic", 50, "", "GREEN")       # the big round voice button
        self._mute_btn._hero = True
        self._mute_btn.setToolTip("Mikrofonu aç / kapat  [F4]")
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        self._interrupt_btn = IconButton("stop", s, "", "MUTED_C")
        self._interrupt_btn.setToolTip("Asistanı sözünün ortasında durdur  [ESC]")
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        self._ctrl_btn = IconButton("sliders", s)
        self._ctrl_btn.setCheckable(True)
        self._ctrl_btn.setToolTip("Kontroller — her gün kullanılan anahtarlar")
        self._ctrl_btn.clicked.connect(self._toggle_controls)
        return dock

    def _build_quick_drawer(self) -> QWidget:
        """Floating panel under the gear: the things you set once."""
        self._BTN_PRI, self._BTN_DIM = btn_css("primary"), btn_css("dim")
        w = HoloPanel("KURULUM", "", parent=self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = w.body
        lay.setSpacing(5)

        def _btn(text, slot, style=None):
            b = QPushButton(text)
            b.setFixedHeight(30)
            b.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.2))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(style or self._BTN_DIM)
            b.clicked.connect(slot)
            lay.addWidget(b)
            return b

        _btn("◉  UZAKTAN KONTROL", self._open_remote, self._BTN_PRI)
        _btn("⊞  MASAÜSTÜ KISAYOLU OLUŞTUR", self._create_desktop_shortcut)
        self._autostart_btn = _btn("◉  OTOMATİK BAŞLAT: KAPALI", self._toggle_autostart)
        _btn("🎧  SES CİHAZLARI", self._open_audio_devices)
        _btn("🧠  HAFIZA", self._open_memory_panel)
        _btn("YETENEKLER VE ARŞİV", self._open_thinking_studio)
        _btn("🧩  EKLENTİLER", self._open_plugin_manager)
        _btn("⚙  EKLENTİ AYARLARI", self._open_plugin_settings)
        # The button is built here with the rest of the drawer; the panel behind
        # it — and the whole providers package — is imported on the click. The
        # drawer used to stutter for a measured 2.104 seconds because a state
        # check imported openwakeword while it was being built, and adding a
        # second thing that does that would undo the fix rather than repeat it.
        # "&&": a single & in a button label is Qt's shortcut marker, and it
        # was being drawn as an underscore — "ENGINE _PROVIDERS".
        _btn("🔌  MOTOR VE SAĞLAYICILAR", self._open_providers)

        w.adjustSize()
        return w

    def _build_controls_drawer(self) -> QWidget:
        """The switches that get flicked every day, in their own panel."""
        w = HoloPanel("KONTROLLER", "", parent=self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = w.body
        lay.setSpacing(5)

        def _row(button, style=None):
            button.setFixedHeight(30)
            button.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.2))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if style:
                button.setStyleSheet(style)
            lay.addWidget(button)
            return button

        fs_btn = _row(QPushButton("⛶  TAM EKRAN  [F11]"), self._BTN_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        holo_btn = _row(QPushButton("⬡  HOLO MASA  [Ctrl+Shift+H]"), self._BTN_DIM)
        def open_holo():
            self._close_controls()
            self._holo_desk_command({"params":{"mode":"open"}})
        holo_btn.clicked.connect(open_holo)

        self._brief_btn = _row(QPushButton())
        self._brief_btn.clicked.connect(self._toggle_brief)

        self._wake_btn = _row(QPushButton())
        self._wake_btn.clicked.connect(self._toggle_wake_word)
        self._wake_sleep_btn = _row(QPushButton())
        self._wake_sleep_btn.clicked.connect(self._tap_wake_manual)
        # Neutral until the real state lands from the background warm-up.
        self._wake_btn.setText("🎙  UYANDIRMA KELİMESİ")
        self._wake_btn.setStyleSheet(self._BTN_DIM)
        self._wake_sleep_btn.hide()

        self._ptt_btn = _row(QPushButton())
        self._ptt_btn.clicked.connect(self._toggle_ptt)
        self._refresh_talk_btns()

        self._hud_btn = _row(QPushButton())
        self._hud_btn.clicked.connect(self._toggle_hud_style)
        self._refresh_hud_btn()

        w.adjustSize()
        return w

    def _warm_wake_state(self) -> None:
        """Work out the wake-word state off the UI thread, once.

        It used to be resolved when the drawer opened, and that made opening the
        drawer take two seconds the first time — measured at 2.10s, all of it
        `import openwakeword` dragging in onnxruntime behind it. The button
        count had nothing to do with it; the Qt thread was simply waiting on an
        import. Afterwards the same check costs about a millisecond, so it only
        ever needed to happen somewhere other than in front of the user.
        """
        def work():
            try:
                self._wake_state()
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            self._wake_btns_sig.emit()
        threading.Thread(target=work, daemon=True, name="wake-state-warm").start()

    def _open_settings_page(self):
        from gui.settings_page import SettingsPage
        self._drawer_btn.setChecked(False)
        if not hasattr(self, '_settings_page'):
            self._settings_page = SettingsPage(self)
        self._settings_page.show()
        self._settings_page.raise_()

    def _choose_route(self, choices):
        from PyQt6.QtWidgets import QInputDialog
        selected = []
        for key, title in [('start', 'Başlangıç'), ('end', 'Varış')]:
            places = choices[key]
            index = 0
            if len(places) > 1:
                labels = [f"{i+1}. {p['name']}" for i,p in enumerate(places)]
                label, ok = QInputDialog.getItem(self, title, 'Yeri seçin', labels, 0, False)
                if not ok:
                    return
                index = labels.index(label)
            selected.append(places[index])
        def work():
            from plugins._map_route import route
            try:
                self._route_result_sig.emit(route(*selected))
            except Exception:
                self._route_result_sig.emit({'error':'Rota alınamadı. Bağlantıyı ve adresleri kontrol edin.'})
        threading.Thread(target=work, daemon=True).start()

    def _show_route(self, result):
        if 'error' in result:
            self._log.append_log('ROTA: ' + result['error'])
            return
        self._explore_city_map()
        self._large_city_map.set_route(result['points'])
        self._map_place_label.setText(f"{result['title']}\n{result['distance']/1000:.1f} km · Yaklaşık {result['duration']/60:.0f} dakika · Araç rotası, canlı trafik yok · OSRM")

    def _show_map_places(self, places):
        if not places:
            return
        chosen = places[0]
        if len(places) > 1:
            from PyQt6.QtWidgets import QInputDialog
            labels = [f"{i+1}. {p['name']}" for i, p in enumerate(places)]
            label, ok = QInputDialog.getItem(self, 'Haritada yer seç', 'Hangi yeri açalım?', labels, 0, False)
            if not ok:
                return
            chosen = places[labels.index(label)]
        self._explore_city_map()
        self._large_city_map.route_points = []
        self._large_city_map.show_center_marker = True
        self._large_city_map.zoom = chosen['zoom']
        self._large_city_map.set_location(chosen['lat'], chosen['lon'])
        self._map_place_label.setText(chosen['name'])
        self._log.append_log('HARİTA: ' + chosen['name'])

    def _holo_desk_command(self, request):
        try:
            params=request.get("params",{})
            mode=params.get("mode","open")
            if mode not in {"open","close","reset","object","status","scan3d"}:
                raise ValueError("Bilinmeyen Holo Masa işlemi")
            if mode=="scan3d":
                desk=getattr(self,"_holo_desk",None)
                if not (desk and desk.camera.isChecked() and desk._last_rgb is not None):
                    request["result"]={"status":"failed","error":"Önce Holo Masa'da kamerayı aç (ekrandaki düğme) ve nesneyi göster."}
                    return
                from core import holo_model
                if not holo_model.token():
                    request["result"]={"status":"failed","error":"Hugging Face anahtarı kayıtlı değil; Holo Masa'daki 'Hugging Face anahtarı' düğmesiyle ekle."}
                    return
                desk.model_from_camera()
                request["result"]={"status":"done","mode":mode}
                return
            if mode=="status":
                desk=getattr(self,"_holo_desk",None)
                request["result"]={"status":"done","visible":bool(desk and desk.isVisible()),
                    "camera_requested":bool(desk and desk.camera.isChecked()),
                    "camera_thread_alive":bool(desk and desk._thread and desk._thread.is_alive()),
                    "hand_control_paused":bool(desk and desk._control_paused),
                    "awaiting_hand_release":bool(desk and desk._await_release),
                    "hands":len(desk.canvas.hands) if desk else 0}
                return
            if mode=="close":
                desk=getattr(self,"_holo_desk",None)
                if desk:desk.stop_camera()
                if desk and self._hud_cam_stack.currentWidget() is desk:
                    self._hud_cam_stack.setCurrentWidget(self.hud)
            else:
                if not hasattr(self,"_holo_desk"):
                    from gui.holo_desk import HoloDesk
                    self._holo_desk=HoloDesk(self)
                    self._holo_desk.back_requested.connect(lambda:self._holo_desk_command({"params":{"mode":"close"}}))
                    self._hud_cam_stack.addWidget(self._holo_desk)
                self._cam_stop.set();self._gesture_stop.set()
                self._hud_cam_stack.setCurrentWidget(self._holo_desk)
                if mode=="reset":self._holo_desk.canvas.reset_view()
                elif mode=="object":
                    text=params.get("text")
                    if text is not None:
                        from core.holo_desk import parse_obj
                        vertices,faces=parse_obj(text)
                        self._holo_desk.canvas.vertices,self._holo_desk.canvas.faces=vertices,faces
                        self._holo_desk.canvas.reset_view()
                    else:self._holo_desk.set_shape(params.get("shape","Küp"))
            if mode=="close" and desk and desk._thread and desk._thread.is_alive():
                request["result"]={"status":"unverified","reason":"Panel kapatıldı; kamera aygıtının bırakılması sürüyor."}
            else:request["result"]={"status":"done","mode":mode,"camera_started":False}
        except Exception as exc:
            request["result"]={"status":"failed","error":str(exc)}
            self._log.append_log(f"HOLO MASA: {exc}")
        finally:
            if request.get("event") is not None:request["event"].set()

    def _show_world_map(self, visible):
        if visible:
            if not hasattr(self, '_earth_explorer'):
                from gui.earth_panel import EarthPanel
                self._earth_explorer = EarthPanel(self)
                self._earth_explorer.back_requested.connect(lambda: self._show_world_map(False))
                self._earth_explorer.normal_map_requested.connect(lambda: self._explore_city_map(world=True))
                self._hud_cam_stack.addWidget(self._earth_explorer)
            self._hud_cam_stack.setCurrentWidget(self._earth_explorer)
        elif self._hud_cam_stack.currentWidget() in (getattr(self, "_city_explorer", None), getattr(self, "_earth_explorer", None)):
            self._hud_cam_stack.setCurrentWidget(self.hud)

    def _explore_city_map(self, *, world=False):
        from gui.location_map import CityMap, tile_position
        if not hasattr(self, '_city_explorer'):
            self._city_explorer = QWidget()
            layout = QVBoxLayout(self._city_explorer)
            layout.setContentsMargins(10, 8, 10, 6)
            toolbar = QHBoxLayout()
            name = QLabel("Dünya Haritası")
            name.setFont(px_font(16, QFont.Weight.DemiBold))
            toolbar.addWidget(name)

            self._map_search_input = QLineEdit()
            self._map_search_input.setPlaceholderText("Şehir, adres veya yer ara")
            self._map_search_input.setAccessibleName("Haritada yer ara")
            self._map_search_input.setMaxLength(500)
            self._map_search_input.setStyleSheet(
                f"QLineEdit {{ color: {C.WHITE}; background: {C.DARK}; "
                f"border: 1px solid {C.PRI_DIM}; border-radius: 6px; padding: 6px 9px; }}"
            )
            self._map_search_input.returnPressed.connect(self._search_city_map)
            toolbar.addWidget(self._map_search_input, 1)

            def button(label, callback):
                widget = QPushButton(label)
                widget.setStyleSheet(btn_css("dim", align="center"))
                widget.clicked.connect(callback)
                toolbar.addWidget(widget)
                return widget

            self._map_search_button = button("Ara", self._search_city_map)
            button("−", lambda: self._large_city_map.zoom_by(-1)).setAccessibleName("Uzaklaştır")
            button("+", lambda: self._large_city_map.zoom_by(1)).setAccessibleName("Yakınlaştır")
            button("Dünya", lambda: self._explore_city_map(world=True))
            button("Konumum", self._center_city_map)
            button("CORE’a dön", lambda: self._show_world_map(False))
            layout.addLayout(toolbar)
            self._map_place_label = QLabel('Haritayı sürükleyerek gezin · Tekerlekle yakınlaştırın')
            self._map_place_label.setWordWrap(True)
            self._map_place_label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(self._map_place_label)
            self._large_city_map = CityMap(self._location_panel.network)
            self._large_city_map.interactive = True
            self._large_city_map.setCursor(Qt.CursorShape.OpenHandCursor)
            layout.addWidget(self._large_city_map, 1)
            attribution = QLabel('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap katkıcıları</a>')
            attribution.setOpenExternalLinks(True)
            layout.addWidget(attribution)
            self._hud_cam_stack.addWidget(self._city_explorer)
            small = self._location_panel.map
            self._large_city_map.zoom = small.zoom
            self._large_city_map.center = small.center or (2 ** small.zoom / 2, 2 ** small.zoom / 2)
        if world:
            self._large_city_map.route_points = []
            self._large_city_map.show_center_marker = False
            self._large_city_map.zoom = 2
            self._large_city_map.center = tile_position(20, 0, 2)
            self._map_place_label.setText("Haritayı sürükleyerek gezin · Tekerlekle yakınlaştırın")
        self._hud_cam_stack.setCurrentWidget(self._city_explorer)
        self._large_city_map.load_tiles()
        self._large_city_map.update()

    def _search_city_map(self):
        place = self._map_search_input.text().strip()
        if not place or not self._map_search_button.isEnabled():
            return
        self._map_search_button.setEnabled(False)
        self._map_place_label.setText("Yer aranıyor…")

        def work():
            from plugins.normal_map import search
            try:
                results = search(place)
                self._map_search_sig.emit(results, "" if results else "Yer bulunamadı. Şehir veya ülkeyi de yazın.")
            except Exception:
                self._map_search_sig.emit([], "Yer arama servisine ulaşılamadı. Tekrar deneyin.")

        threading.Thread(target=work, daemon=True, name="friday-map-search").start()

    def _finish_map_search(self, places, message):
        self._map_search_button.setEnabled(True)
        if self._hud_cam_stack.currentWidget() is not self._city_explorer:
            return
        if places:
            self._map_place_label.clear()
            self._show_map_places(places)
        else:
            self._map_place_label.setText(message)

    def _center_city_map(self):
        small = self._location_panel.map
        if small.center is None:
            self._log.append_log('HARİTA: Güncel konum henüz alınamadı.')
            return
        self._large_city_map.route_points = []
        self._large_city_map.show_center_marker = True
        self._large_city_map.zoom = small.zoom
        self._large_city_map.center = small.center
        self._map_place_label.setText(self._location_panel.city.text() + ' · Yaklaşık konum')
        self._large_city_map.load_tiles()
        self._large_city_map.update()

    def _toggle_drawer(self, checked: bool):
        if checked:
            self._close_controls()
            self._position_quick_drawer()
            self._quick_drawer.show()
            self._quick_drawer.raise_()
        else:
            self._quick_drawer.hide()

    def _toggle_controls(self, checked: bool):
        if checked:
            self._close_setup()
            self._refresh_wake_btns()   # cheap now: the state was warmed at boot
            self._position_ctrl_drawer()
            self._ctrl_drawer.show()
            self._ctrl_drawer.raise_()
        else:
            self._ctrl_drawer.hide()

    def _close_setup(self):
        if hasattr(self, "_quick_drawer"):
            self._quick_drawer.hide()
        if hasattr(self, "_drawer_btn"):
            self._drawer_btn.setChecked(False)

    def _close_controls(self):
        if hasattr(self, "_ctrl_drawer"):
            self._ctrl_drawer.hide()
        if hasattr(self, "_ctrl_btn"):
            self._ctrl_btn.setChecked(False)

    def _place_drawer(self, drawer, left: int, above_dock: bool = False):
        _W = 270
        drawer.setFixedWidth(_W)
        drawer.adjustSize()
        h = drawer.sizeHint().height()
        if above_dock and hasattr(self, "_dock"):
            top = self._dock.y() - h - 12
        else:
            top = self._header.height() + 8 if hasattr(self, "_header") else 60
        x = max(12, min(int(left), max(12, self.centralWidget().width() - _W - 12)))
        drawer.setGeometry(x, int(top), _W, h)

    def _position_quick_drawer(self):
        if hasattr(self, "_quick_drawer"):
            x = max(12, self._drawer_btn.mapTo(self.centralWidget(), QPoint(0, 0)).x() - 8)
            self._place_drawer(self._quick_drawer, x)

    def _position_ctrl_drawer(self):
        # Under its own header button rather than under the other one's.
        if hasattr(self, "_ctrl_drawer"):
            left = 12
            try:
                btn_x = self._ctrl_btn.mapTo(self.centralWidget(), QPoint(0, 0)).x()
                left = max(12, btn_x + self._ctrl_btn.width() - 270)
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            self._place_drawer(self._ctrl_drawer, left, above_dock=True)

    def _build_input_row(self) -> QWidget:
        box = CommandFrame()
        box.setFixedHeight(42)
        row = QHBoxLayout(box)
        row.setContentsMargins(6, 0, 4, 0)
        row.setSpacing(8)
        attach = IconButton("attach", 34)
        attach.setToolTip("Dosya veya klasör ekle")
        attach.clicked.connect(lambda: self._drop_zone._browse())
        row.addWidget(attach)
        prompt = QLabel("›")
        prompt.setFont(px_font(22, QFont.Weight.Light))
        prompt.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        row.addWidget(prompt)

        self._input = QLineEdit()
        self._input.setPlaceholderText(f"{self._assistant_name} ile konuş…")
        self._input.setFont(px_font(15))
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: transparent; color: {C.WHITE};
                border: none; padding: 0;
                selection-background-color: {C.PRI_GHO};
            }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input, stretch=1)

        send = IconButton("send", 34)
        send.setToolTip("Gönder  [Enter]")
        send.clicked.connect(self._send)
        row.addWidget(send)
        return box

    def _build_content_panel(self) -> QWidget:
        """
        Panel below the HUD — shows search results, news, briefings, reviews.
        Hidden by default; appears when show_content() is called.
        """
        w = HoloPanel("ÖZET", "")
        w.setObjectName("ContentPanel")
        w.hide()
        # The panel paints its own title and time; these stand in for the
        # labels that used to hold them, so everything that sets them still does.
        self._content_title_lbl = PanelText(w, "title")
        self._content_ts_lbl = PanelText(w, "code")

        self._code_cancel_btn = IconButton("stop", 22, "", "MUTED_C")
        self._code_cancel_btn.setToolTip("Kod Ajanını durdur (devam eden işlem güvenle iptal edilir)")
        self._code_cancel_btn.clicked.connect(self._cancel_code_job)
        self._code_cancel_btn.hide()
        w.add_header_widget(self._code_cancel_btn)

        dismiss = IconButton("close", 22)
        dismiss.setToolTip("Kapat")
        dismiss.clicked.connect(w.hide)
        w.add_header_widget(dismiss)

        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(px_font(15))
        self._content_display.setMinimumHeight(60)
        self._content_display.setFrameShape(QFrame.Shape.NoFrame)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                selection-background-color: {C.PRI_GHO};
            }}
        """ + scroll_css())
        w.body.addWidget(self._content_display)
        # Yalnızca süreyi yenilemek için çalışan yerel sayaç; API'ye istek yapmaz.
        self._code_job_snapshot = None
        self._code_job_clock = QTimer(self)
        self._code_job_clock.setInterval(1000)
        self._code_job_clock.timeout.connect(self._refresh_code_job_clock)
        return w

    def _reveal_below_hud(self, panel: QWidget, want: int) -> None:
        """Show a panel under the HUD at a usable height.

        Checked every time, not only the first: showing the quiz gives the
        content panel a height of 0 while leaving it "visible", so the next
        search result, review or finished task landed in a panel nobody could
        see."""
        panel.show()
        split = self._center_split
        idx = split.indexOf(panel)
        sizes = split.sizes()
        if idx < 0 or sizes[idx] >= 60:
            return
        total = sum(sizes) or split.height()
        new = [0] * len(sizes)
        new[0] = max(total - want, 120)
        new[idx] = want
        split.setSizes(new)

    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        import time as _time
        if title == "FRIDAY Düşünce Stüdyosu — Mod Seçici":
            self._open_thinking_studio()
            return
        self._code_cancel_btn.hide()
        # The panel opens below the head, so the head looks down at it. It is a
        # tiny thing that answers "did that land?" before you read a word.
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Only the app's own label is upper-cased ("NEWS — …"); what follows the
        # dash is a search or a name in the user's language, and str.upper()
        # applies English rules to it (Turkish "istanbul" -> "ISTANBUL").
        label, dash, rest = str(title or "").partition(" — ")
        self._content_title_lbl.setText((label.upper() + dash + rest)[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        self._reveal_below_hud(self._content_panel, 220)

    # ── the coding agent, live ───────────────────────────────────────────────
    # The panel under the head shows a coding job while it runs: what was asked,
    # the plan, every file with its state, and the steps as they happen. Drawn
    # from a snapshot the job publishes on every step, so this slot never reads
    # anything a worker thread is still changing.
    _JOB_STATES = {
        "waiting": ("TEXT_DIM", "○"), "writing": ("PRI", "✎"),
        "done": ("GREEN", "✓"), "fixing": ("ACC2", "↻"),
        "skipped": ("TEXT_DIM", "–"), "failed": ("RED", "✕"),
        "broken": ("RED", "!"),
    }
    _JOB_PHASES = ("reading", "planning", "writing", "checking", "testing")
    _JOB_PHASE_NAMES = {
        "reading": "OKUMA", "planning": "PLANLAMA", "writing": "YAZMA",
        "checking": "KONTROL", "testing": "TEST",
    }
    _JOB_STATUS_NAMES = {
        "starting": "BAŞLIYOR", "done": "BİTTİ", "failed": "BAŞARISIZ",
        "nothing changed": "DEĞİŞİKLİK YOK",
        "finished with problems": "SORUNLU BİTTİ",
        "cancelling": "İPTAL İSTENDİ", "cancelled": "İPTAL EDİLDİ",
    }

    def _cancel_code_job(self) -> None:
        """Qt thread: set a cancellation flag; never block waiting for models."""
        from actions import dev_agent
        if dev_agent.request_code_agent_cancel():
            self._code_cancel_btn.hide()

    def _refresh_code_job_clock(self) -> None:
        """API yanıtı gelmese de saniyeleri yenile; başka paneli ezme."""
        job = self._code_job_snapshot
        if not job or job.get("finished"):
            self._code_job_clock.stop()
            return
        if (self._content_panel.isVisible()
                and self._content_title_lbl.text().startswith("KOD AJANI — ")):
            self._show_code_job(job)
        else:
            self._code_job_clock.stop()

    def _ar_view(self):
        view = getattr(self, "_ar", None)
        if view is None:
            from gui.ar_view import ArView
            # The whole window, not one panel: the camera fills the interface
            # and the cards float over everything until the view is closed.
            view = self._ar = ArView(self.centralWidget())
            view.hide()
            view.closed.connect(view.hide)
            view.topic_requested.connect(self._ar_topic)
            self.centralWidget().installEventFilter(self)
        return view

    def _fit_ar(self):
        for name in ("_ar", "_debate"):
            view = getattr(self, name, None)
            if view is not None and not view.isHidden():
                view.setGeometry(self.centralWidget().rect())

    def _ar_topic(self, topic: str):
        """Slot — a chip on the AR HUD was tapped: switch what it shows."""
        if topic == "room":
            self._debate_command("open", {"voice": True})
            return
        try:
            from plugins import ar_hud
            build = ar_hud.BUILDERS[topic]
        except Exception:
            return
        view = self._ar_view()
        camera = view.frame is not None or topic == "books"

        def work():
            try:
                payload = build({})
            except Exception as exc:
                payload = {"title": "HUD", "subtitle": "açılamadı", "pages": [[{
                    "meta": "hata", "title": (str(exc) or type(exc).__name__)[:200], "body": ""}]]}
            payload["topic"], payload["camera"] = topic, camera
            payload["keep_camera"] = True
            self._ar_sig.emit(payload)
        threading.Thread(target=work, daemon=True, name=f"ar-chip-{topic}").start()

    def _agent_overlay_cmd(self, command: str, data):
        """Slot — the desktop-wide status pill and click ring of the screen agent."""
        data = data if isinstance(data, dict) else {}
        ov = getattr(self, "_agent_overlay", None)
        if ov is None and command != "hide":
            from gui.agent_overlay import AgentOverlay
            ov = self._agent_overlay = AgentOverlay()
        try:
            if ov is not None:
                if command == "status":
                    ov.status(data.get("text", ""), data.get("sub", ""), data.get("plan"), data.get("progress", 0))
                elif command == "ring":
                    ov.ring(str(data.get("kind") or "click"))
                elif command == "card":
                    ov.show_card(data.get("card") or {})
                else:
                    ov.conceal()
        finally:
            done = data.get("done")
            if done is not None:
                done.set()                       # the worker may wait for the overlay to be gone

    def _step_aside(self, working: bool):
        """Slot — the screen agent is using the computer: minimise so FRIDAY's
        own window never covers what it must click; come back when it is done."""
        if working:
            self._was_maximized = self.isMaximized()
            self.showMinimized()
        else:
            if getattr(self, "_was_maximized", False):
                self.showMaximized()
            else:
                self.showNormal()
            self.raise_()
            self.activateWindow()

    def _debate_view(self):
        view = getattr(self, "_debate", None)
        if view is None:
            from gui.debate_room import DebateRoomView
            view = self._debate = DebateRoomView(self.centralWidget())
            view.hide()
            view.closed.connect(view.hide)
            self.centralWidget().installEventFilter(self)
        return view

    def _debate_command(self, command: str, data):
        """Slot — Qt main thread. open | say | continue | summary | stop | close | voice_on | voice_off."""
        data = data if isinstance(data, dict) else {}
        if command == "open":
            view = self._debate_view()
            ar = getattr(self, "_ar", None)
            if ar is not None and not ar.isHidden():
                ar.close_view()
            view.setGeometry(self.centralWidget().rect())
            view.show()
            view.raise_()
            try:
                from gui.click_fx import reveal
                reveal(view)
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
            view.open(str(data.get("topic") or ""), data.get("voice"))
            return
        view = getattr(self, "_debate", None)
        if view is None or view.isHidden():
            return
        if command == "say":
            view.say(str(data.get("text") or ""))
        else:
            view.command(command)

    def debate_is_open(self) -> bool:
        view = getattr(self, "_debate", None)
        return view is not None and not view.isHidden()

    def _show_ar(self, payload):
        """Slot — Qt main thread. Camera behind, hologram pages in front."""
        if not isinstance(payload, dict):
            return
        view = self._ar_view()
        view.show_payload(payload)
        view.setGeometry(self.centralWidget().rect())
        view.show()
        view.raise_()
        try:
            from gui.click_fx import reveal
            reveal(view)
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        if payload.get("keep_camera") and view.frame is not None:
            pass                                    # a chip switch: the camera is already running
        elif payload.get("camera", True):
            view.start_camera()
        else:
            view.stop_camera()
            view.camera_note = "Kamera kapalı"
        view.setFocus()

    def _ar_command(self, command: str):
        view = getattr(self, "_ar", None)
        if view is None or view.isHidden():
            return
        if command.startswith("pick:"):
            view.pick(command[5:])
            return
        if command == "rescan":
            view.start_scan()
            return
        if command == "next":
            view.turn(1)
        elif command == "prev":
            view.turn(-1)
        elif command == "close":
            view.close_view()

    def _show_hud_card(self, card):
        """Slot — Qt main thread. One HUD card on the right of the centre view."""
        if not isinstance(card, dict):
            return
        cards = getattr(self, "_hud_cards", None)
        if cards is None:
            from gui.hud_cards import HudCards
            cards = self._hud_cards = HudCards(self.hud)
        cards.push(card)

    def _on_code_holo_event(self, event):
        """Slot — Qt main thread. Draws the coding agent's live hologram."""
        if not isinstance(event, dict):
            return
        holo = getattr(self, "_code_holo", None)
        if holo is None:
            from gui.code_holo import CodeHolo
            holo = self._code_holo = CodeHolo(self.hud)
        holo.on_event(event)

    def _show_code_job(self, job: dict):
        """Slot — Qt main thread. Draws the coding agent's progress."""
        import time as _time
        if not job:
            return
        self._code_job_snapshot = dict(job)
        if job.get("finished"):
            self._code_job_clock.stop()
        elif not self._code_job_clock.isActive():
            self._code_job_clock.start()
        e = self._esc
        col = lambda name: getattr(C, name, C.TEXT)
        status = job.get("status", "")
        finished = job.get("finished")
        self._code_cancel_btn.setVisible(
            not bool(finished) and not bool(job.get("cancel_requested"))
            and status not in ("cancelling", "cancelled"))
        took = (finished or _time.time()) - job.get("started", _time.time())

        # Phase strip: where in the job it is, readable at a glance.
        strip = []
        phases = list(job.get("phases") or self._JOB_PHASES)
        phase = job.get("phase", status)
        here = phases.index(phase) if phase in phases else -1
        for i, ph in enumerate(phases):
            c = C.GREEN if i < here else C.TEXT_DIM
            if i == here:
                c = C.RED if status == "failed" else C.GREEN if finished and status == "done" else C.PRI
            mark = "●" if i <= here else "○"
            strip.append(f'<span style="color:{c};">{mark} {self._JOB_PHASE_NAMES.get(ph, ph.upper())}</span>')
        if finished:
            fin = C.GREEN if status == "done" else (C.RED if status == "failed" else C.ACC2)
            strip.append(f'<span style="color:{fin};"><b>● {e(self._JOB_STATUS_NAMES.get(status, status.upper()))}</b></span>')

        parts = [f'<div style="color:{C.TEXT}; font-family:Courier New;">',
                 f'<div style="color:{C.TEXT_DIM};">{"  ".join(strip)}'
                 f'&nbsp;&nbsp;·&nbsp;&nbsp;{took:.0f}s</div>']
        if finished and job.get("result"):
            parts.append(f'<div style="margin-top:6px;">{e(job["result"])}</div>')
        parts.append(f'<div style="margin-top:6px;"><span style="color:{C.TEXT_DIM};">'
                     f'İSTEK&nbsp;</span>{e(job.get("request", ""))}</div>')
        if job.get("model_attempt"):
            parts.append(f'<div><span style="color:{C.TEXT_DIM};">'
                         f'DENENEN MODEL&nbsp;</span>{e(job["model_attempt"])}</div>')
        if job.get("model_used"):
            parts.append(f'<div><span style="color:{C.TEXT_DIM};">'
                         f'YANIT VEREN MODEL&nbsp;</span>{e(job["model_used"])}</div>')
        if job.get("summary"):
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin:8px 0;">{e(job["summary"])}</div>')
        files = job.get("files") or {}
        if files:
            parts.append(f'<div style="color:{C.TEXT_DIM}; margin-top:4px;">DOSYALAR</div>')
            for path, f in files.items():
                cname, mark = self._JOB_STATES.get(f.get("state", ""), ("TEXT_DIM", "·"))
                verb = "yeni " if f.get("action") == "create" else ""
                parts.append(
                    f'<div><span style="color:{col(cname)};">{mark}</span>&nbsp;'
                    f'<span style="color:{C.WHITE};">{e(path)}</span>&nbsp;'
                    f'<span style="color:{C.TEXT_DIM};">{verb}{e(f.get("what", ""))[:110]}'
                    f'</span></div>')
        # Newest first, so the latest step sits under the plan and the whole
        # state of the job is visible without scrolling in a 220-pixel panel.
        steps = job.get("steps") or []
        if steps:
            parts.append(f'<div style="color:{C.TEXT_DIM}; margin-top:8px;">'
                         f'İŞLEMLER — en yeni üstte</div>')
            for t, msg in reversed(steps[-14:]):
                parts.append(f'<div><span style="color:{C.TEXT_DIM};">{float(t):6.1f}s'
                             f'</span>&nbsp;{e(msg)}</div>')
        parts.append("</div>")

        # Only the app's own label is upper-cased — the folder name after the
        # dash is the user's, in their language (see _show_content).
        title = (f"KOD AJANI — {job.get('folder', '')}")[:48]
        first = self._content_title_lbl.text() != title
        self._content_title_lbl.setText(title)
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        bar = self._content_display.verticalScrollBar()
        keep = 0 if first or (finished and status == "failed") else bar.value()
        self._content_display.setHtml("".join(parts))
        # setHtml jumps to the top; put the reader back where they were.
        bar.setValue(keep)
        if first:
            self.hud.glance(0.0, -0.85, hold=1.3)
        self._reveal_below_hud(self._content_panel, 260)

    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.

    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: FRIDAY says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — Qt main thread. Lays a document review into the content panel."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:{DISPLAY_CSS}; font-size:13px;">']

        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')

        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')
            if f.get("quote"):
                # The document's own wording, visually separated from the
                # explanation so the two are never mistaken for each other.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')
            parts.append('</div>')

        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')
            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')
        parts.append('</div>')

        import time as _time
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Left as written, not upper-cased. The other content-panel titles are
        # the app's own English labels, but this one is the document's name in
        # the user's language, and str.upper() applies English casing rules to
        # it: Turkish "Sözleşmesi" comes back "SÖZLEŞMESI", having lost the
        # dotted capital İ. Python has no locale-aware upper to reach for, and
        # imposing one language's rules on all of them is the bug, not the fix.
        self._content_title_lbl.setText((title or "Belge")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)
        self._reveal_below_hud(self._content_panel, 260)

    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message FRIDAY reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.

    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(px_font(12, QFont.Weight.DemiBold if primary else QFont.Weight.Normal,
                          spacing=1.0 if primary else 0.0))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(30)
        b.setStyleSheet(btn_css("primary" if primary else "dim"))
        return b

    def _build_quiz_panel(self) -> QWidget:
        w = HoloPanel("SINAV", "")
        w.setObjectName("QuizPanel")
        w.hide()
        self._quiz_title_lbl = PanelText(w, "title")
        self._quiz_count_lbl = PanelText(w, "code")

        quit_btn = IconButton("close", 22)
        quit_btn.setToolTip("Kapat")
        quit_btn.clicked.connect(self._hide_quiz)
        w.add_header_widget(quit_btn)

        lay = w.body
        lay.setSpacing(8)

        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(px_font(15))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)

        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(5)
        lay.addWidget(self._quiz_answers)

        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(px_font(12))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)

        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("İLERİ  →", primary=True)
        self._quiz_next_btn.setFixedWidth(120)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)

        self._quiz = None
        return w

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — Qt main thread. Puts a fresh quiz on the board."""
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "SINAV").upper()[:48])
        self.hud.glance(0.0, -0.85, hold=1.3)
        self._reveal_below_hud(self._quiz_panel, 250)
        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()

        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)
        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(hud_font(9))
            field.setPlaceholderText("Yanıtınız")
            field.setStyleSheet(f"""
                QLineEdit {{
                    background: {C.PANEL2}; color: {C.WHITE};
                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;
                }}
                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}
            """)
            send = self._quiz_btn("YANITLA", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })

        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "✓  doğru", C.GREEN
        elif verdict is False:
            mark, colour = "✕  " + str(q.get("answer", "")), C.RED
        else:
            # Open answers and near-miss gap-fills are FRIDAY's to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            mark, colour = "…  not edildi — bu yanıtı değerlendireceğim", C.ACC2
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()

        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("BİTİR  →" if last else "İLERİ  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None

        self._log.append_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")

        # Hand it back to FRIDAY as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        self._status_strip = StatusStrip()
        self._status_strip.set_right(
            "F4 MUTE   ·   F11 FULLSCREEN   ·   ESC INTERRUPT")
        self._refresh_status_strip()
        return self._status_strip

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        from core import activity
        activity.record("files", f"Dosya yüklendi: {p.name}", "ok")
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        if cat == "folder":
            n = self._drop_zone._folder_files
            self._file_hint.setText(
                f"{icon}  {p.name}  ·  {n} files  ·  Tell {self._assistant_name} "
                f"what to change in it")
            self._log.append_log(f"FOLDER: {p.name} ({n} files) loaded")
            if self.on_text_command:
                msg = (
                    f"[FOLDER_UPLOADED] path={path} | name={p.name} | files={n} | "
                    f"Briefly tell the user the project folder '{p.name}' is loaded "
                    f"and that you can improve, fix or extend it with the coding "
                    f"model — ask what they want changed. When they say, call "
                    f"dev_agent with mode='improve' and their request as the "
                    f"description."
                )
                threading.Thread(target=self.on_text_command, args=(msg,),
                                 daemon=True).start()
            return
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name}  ·  {size}  ·  {self._assistant_name}’a bu dosyayla ne yapılacağını söyleyin")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        berr   = result[4] if len(result) >= 5 else ""
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw,
                               bind_error=berr)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Uzaktan erişim anahtarı oluşturuldu — elle bağlantı: {manual or url}")

    # ── Auto-start ──────────────────────────────────────────────────────────────

    # Start-with-the-computer entries: today's name first, then the one a version before the
    # rename made (an existing old entry is moved to the new name, never left behind)
    _AUTOSTART_NAMES = ("FRIDAY", "AETHER_AI")
    _MAC_PLISTS = ("com.friday.assistant.plist", "com.aether.assistant.plist")
    _LINUX_DESKTOPS = ("friday.desktop", "aether.desktop")

    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                try:
                    found = {}
                    for name in self._AUTOSTART_NAMES:
                        try:
                            found[name] = winreg.QueryValueEx(key, name)[0]
                        except FileNotFoundError as _swallowed_exc:
                            _swallowed(_swallowed_exc)
                    new, old = self._AUTOSTART_NAMES
                    if old in found:                       # move the old entry under FRIDAY's name
                        try:
                            if new not in found:
                                winreg.SetValueEx(key, new, 0, winreg.REG_SZ, found[old])
                            winreg.DeleteValue(key, old)
                        except OSError as _swallowed_exc:
                            _swallowed(_swallowed_exc)
                    return bool(found)
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return any((Path.home() / "Library" / "LaunchAgents" / n).exists() for n in self._MAC_PLISTS)
            else:
                return any((Path.home() / ".config" / "autostart" / n).exists() for n in self._LINUX_DESKTOPS)
        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent.parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    for name in self._AUTOSTART_NAMES:
                        try:
                            winreg.DeleteValue(reg, name)
                        except FileNotFoundError as _swallowed_exc:
                            _swallowed(_swallowed_exc)
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, self._AUTOSTART_NAMES[0], 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / self._MAC_PLISTS[0]
                if currently_on:
                    for n in self._MAC_PLISTS:
                        (plist_dir / n).unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.friday.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / self._LINUX_DESKTOPS[0]
                if currently_on:
                    for n in self._LINUX_DESKTOPS:
                        (desk_dir / n).unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Otomatik başlatma {'açıldı' if enabled else 'kapatıldı'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Otomatik başlatma başarısız — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        self._autostart_btn.setText("◉  OTOMATİK BAŞLAT: AÇIK" if enabled else "◉  OTOMATİK BAŞLAT: KAPALI")
        self._autostart_btn.setStyleSheet(btn_css("on" if enabled else "off"))

    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)
        # The briefing is a routine now (core/routines); the switch drives it.
        try:
            from core.routines import desktop as _routines
            _routines.set_builtin_enabled("briefing", new_val)
        except Exception as e:
            print(f"[Routines] briefing switch not mirrored: {e}")

    # ── Wake word settings ───────────────────────────────────────────────────

    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
        # Before FridayLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        return {"ready": ready, "enabled": enabled, "awake": True}

    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return
        if self._wake_busy:
            self._wake_btn.setEnabled(False)
            self._wake_btn.setText(self._wake_feedback)
            return
        st = self._wake_state()
        _on, _off = btn_css("on"), btn_css("off")
        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("⬇  UYANDIRMA MODELİNİ İNDİR")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        elif st["enabled"]:
            self._wake_btn.setText("🎙  UYANDIRMA: AÇIK")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("😴  ŞİMDİ UYU" if st["awake"] else "👂  ŞİMDİ UYAN")
            self._wake_sleep_btn.setStyleSheet(_off)
        else:
            self._wake_btn.setText("🎙  UYANDIRMA: KAPALI")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

    def _refresh_talk_btns(self):
        """Repaint the push-to-talk row from the saved setting."""
        if not hasattr(self, "_ptt_btn"):
            return
        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled

        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"🎚  BASILI TUT KONUŞ: {chord_label()}" if ptt
                              else "🎚  BASILI TUT KONUŞ: KAPALI")
        self._ptt_btn.setStyleSheet(btn_css("on" if ptt else "off"))
        self._ptt_btn.setToolTip(
            "Tuşu basılı tutana kadar mikrofon kapalı kalır; siz basılı "
            "tutmazken ses gönderilmez." if ptt
            else "Mikrofonu sürekli dinletmek yerine konuşmak için tuşu basılı tutun.")

    def _refresh_hud_btn(self):
        from memory.config_manager import get_hud_style
        face = get_hud_style() == "face"
        # Neither state is "off", so both read as active — this is a choice
        # between two things, not a switch with a disabled side.
        self._hud_btn.setText("🧑  GÖRÜNÜM: HAREKETLİ YÜZ" if face
                              else "◉  GÖRÜNÜM: REAKTÖR")
        self._hud_btn.setStyleSheet(btn_css("choice"))
        self._hud_btn.setToolTip(
            "FRIDAY’ın konuşmasına ve durumuna göre hareket eden "
            "bir yüz. Reaktöre geçmek için tıklayın."
            if face else
            "Duruma ve sesinize göre hareket eden 3B reaktör. "
            "Hareketli yüze geçmek için tıklayın.")

    def _toggle_hud_style(self):
        """Swap the centrepiece. Both objects stay in memory, so the change is
        instant and switching back costs nothing."""
        from memory.config_manager import get_hud_style, save_hud_style
        want = "core" if get_hud_style() == "face" else "face"
        save_hud_style(want)
        try:
            self.hud.hud_style = want
            self.hud.update()
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        self._refresh_hud_btn()
        self._log.append_log(
            "SYS: Görünüm hareketli yüze geçirildi." if want == "face"
            else "SYS: Görünüm reaktöre geçirildi.")

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                self._log.append_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False
        self._apply_ptt_shortcut(want and scope != "global")
        self._voice_ptt = bool(want)
        self._refresh_talk_btns()
        self._sync_voice_presentation()
        self._style_mute_btn()

    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.

        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence

        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)

    def _toggle_wake_word(self):
        if self._wake_busy:
            return
        st = self._wake_state()
        enable = not st["enabled"]
        install = enable and not st["ready"]
        self._wake_busy = True
        self._wake_feedback = ("Ses modeli kuruluyor…" if install else
                               "Algılayıcı açılıyor…" if enable else "Kapatılıyor…")
        self._refresh_wake_btns()

        def work():
            try:
                if install:
                    from core.wake_word import install_and_download
                    ok, msg = install_and_download(logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                    if not ok:
                        self._wake_dl_sig.emit(False, msg)
                        return
                if self.on_wake_toggle is None:
                    raise RuntimeError("Ses oturumu henüz hazır değil.")
                status = self.on_wake_toggle(enable)
                if status != ("enabled" if enable else "disabled"):
                    raise RuntimeError("Uyandırma ayarı uygulanamadı. Ses modelini kontrol edip tekrar deneyin.")
                self._wake_dl_sig.emit(True, "Hey FRIDAY açık." if enable else "Hey FRIDAY kapalı.")
            except Exception as exc:
                self._wake_dl_sig.emit(False, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_wake_install_done(self, ok: bool, msg: str):
        self._wake_busy = False
        self._wake_feedback = "" if ok else msg
        self._log_sig.emit(f"SYS: {msg}")
        self._refresh_wake_btns()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception as _swallowed_exc:
                _swallowed(_swallowed_exc)
        self._refresh_wake_btns()

    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return
        self._brief_btn.setText("☀  SABAH ÖZETİ: AÇIK" if enabled else "☀  SABAH ÖZETİ: KAPALI")
        self._brief_btn.setStyleSheet(btn_css("on" if enabled else "off"))

    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            self._customize_overlay.hide()
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "FRIDAY") or "FRIDAY",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            parent=cw,
        )
        ow, oh = CustomizeOverlay._OW, CustomizeOverlay._OH
        oh = min(oh, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        ov.show()
        self._customize_overlay = ov

    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        from memory.config_manager import normalized_assistant_name
        self._assistant_name = normalized_assistant_name(name)
        display = self._assistant_name.upper()
        self.setWindowTitle(self._wordmark(display))
        self._title_lbl.setText(self._wordmark(display))
        self._title_lbl.setToolTip(self._subtitle(display))
        self._log._ai_name_lc = self._assistant_name.lower()
        self._input.setPlaceholderText(f"{self._assistant_name} ile konuş…")
        self.hud._assistant_name = display

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        try:
            from memory.config_manager import update_config
            fields = {"assistant_name": self._assistant_name, "user_name": user_name.strip()}
            if ui_color:
                fields["ui_color"] = ui_color.strip().lower()
                fields["ui_design"] = "arc-mavi-v1"
            update_config(**fields)
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")

        self._refresh_identity_rows()

        if voice_changed and self.on_voice_change:
            self.on_voice_change()

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and show it."""
        cw = self.centralWidget()
        ov.adjustSize()
        ov.setGeometry(
            max(0, (cw.width()  - ov.width())  // 2),
            max(0, (cw.height() - ov.height()) // 2),
            ov.width(), ov.height(),
        )
        ov.show()
        ov.raise_()

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Engine & providers ───────────────────────────────────────────────────

    def _open_providers(self):
        """Open the engine panel. Everything it needs is imported on this call.

        A failure here must not take the drawer with it — the folder can be
        deleted, which is the point of it being a folder, and the honest answer
        to that is a line in the log rather than a traceback.
        """
        try:
            ov = ProvidersOverlay(parent=self.centralWidget())
        except ImportError:
            self._log.append_log(
                "SYS: The providers folder is not installed — "
                "the assistant runs on Gemini Live.")
            return
        except Exception as e:
            self._log.append_log(f"SYS: Provider settings unavailable: {e}")
            return
        ov.changed.connect(self._on_providers_applied)
        self._centre_overlay(ov)
        self._providers_overlay = ov        # keep a reference so it isn't GC'd

    def _on_providers_applied(self):
        """Rebuild the session so the new engine takes over.

        Reuses the audio-device callback rather than adding a second one: both
        mean 'the conversation has to be rebuilt', main.py already keeps the
        transcript across such a rebuild through session resumption, and one
        path that is known to work is better than two that look alike."""
        self._refresh_identity_rows()
        self._log.append_log("SYS: Engine settings saved — reconnecting.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_memory_panel(self):
        """The memory now has its own page in Settings (gui/memory_view.py):
        the old small overlay showed only the facts, and nobody found it."""
        self._open_settings_page()
        self._settings_page.show_category('Hafıza')

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, title: str, detail: str, token: str):
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(lambda accepted: self._on_confirm_answered(accepted, token))
        self._centre_overlay(ov)
        self._confirm_overlay = ov

    def _hide_confirm_banner(self):
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None

    def _on_confirm_answered(self, accepted: bool, token: str):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted), token)
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        ov.setGeometry(cw.rect())
        ov.show()
        ov.raise_()

    def _open_plugin_settings(self):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        ow = PluginSettingsOverlay._OW
        oh = min(560, cw.height() - 16)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.show()
        ov.raise_()
        self._plugin_settings_overlay = ov   # keep a reference so it isn't GC'd

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                self._clipboard_sig.emit(text)
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)

    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - self._DOCK_H - 32
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    # ────────────────────────────────────────────────────────────────────────────

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()

    def _toggle_mute(self):
        # A deliberate press settles the question: whatever the video did, or is
        # about to do, the user has now said what they want.
        self._video_auto_muted = False
        self._set_muted(not self._muted)

    def _set_muted(self, muted: bool, note: str = ""):
        muted = bool(muted)
        if muted == self._muted:
            return
        self._muted = muted
        self.hud.muted = muted
        self._style_mute_btn()
        if muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted." + (f" {note}" if note else ""))
        else:
            self._apply_state("LISTENING")
            message = ("SYS: Realtime ses aktarımı motor ayarlarında kapalı." if
                       self._realtime_mode and not self._realtime_mic_permitted else "SYS: Microphone active.")
            self._log.append_log(message + (f" {note}" if note else ""))

    def _style_mute_btn(self):
        self._mute_btn._hero_off = bool(self._muted or (self._realtime_mode and not self._realtime_mic_permitted))
        if self._realtime_mode and not self._realtime_mic_permitted:
            self._mute_btn.set_look("mic_off", "SES AKTARIMI KAPALI", "MUTED_C")
            self._mute_btn.setToolTip("Realtime ses aktarımı motor ayarlarında kapalı. F4 yalnızca yerel mikrofonu değiştirir.")
        elif self._muted:
            self._mute_btn.set_look("mic_off", "MİKROFON KAPALI", "MUTED_C")
            self._mute_btn.setToolTip("Mikrofonu aç / kapat  [F4]")
        else:
            self._mute_btn.set_look("mic", "MİKROFON AÇIK", "GREEN")
            self._mute_btn.setToolTip("Mikrofonu aç / kapat  [F4]")
        self._refresh_status_strip()

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        from core.camera_scan import is_scan_command
        from plugins.normal_map import map_command_for_text

        self._log.append_log(f"You: {txt}")

        if txt.rstrip(".!?").casefold() in {"kitabı araştır", "bu kitabı araştır", "kitabı yansıt"}:
            self._research_scan("", True)
            return
        if is_scan_command(txt):
            self._start_camera_scan()
            return
        map_command = map_command_for_text(txt)
        if map_command is not None:
            self._show_world_map(map_command)
            return
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _apply_mode_note(self, note: str):
        if hasattr(self, "_state_chip"):
            self._state_chip.set_note(note)

    def _apply_state(self, state: str):
        self._conversation_state = state
        self._sync_voice_presentation()
        if getattr(self, "_control_center", None) is not None:
            self._control_center.set_state(self.hud.state, state == "SPEAKING", self._muted)

    # ── Control Centre ─────────────────────────────────────────────────────────
    def _set_control_center(self, opened: bool) -> None:
        """Show the Control Centre (network + live activity) where the core
        sits, or give the centre back to the core."""
        if opened:
            if getattr(self, "_control_center", None) is None:
                from gui.control_center import ControlCenter
                cc = self._control_center = ControlCenter(self._hud_cam_stack)
                cc.back_requested.connect(lambda: self._set_control_center(False))
                cc.talk_requested.connect(self._talk_from_control_center)
                cc.settings_requested.connect(self._settings_for_apps)
                self._hud_cam_stack.addWidget(cc)
                if self.__dict__.get("_chess_panel") is None:
                    self._hud_cam_stack.currentChanged.connect(self._sync_cc_btn)
            self._control_center.set_state(self.hud.state, self.hud.speaking, self._muted)
            self._control_center.set_system_metrics(getattr(self, "_last_metrics_snapshot", {}))
            self._control_center.set_engine_status(self._engine_phase, self._active_engine_mode)
            self._hud_cam_stack.setCurrentWidget(self._control_center)
        elif self._hud_cam_stack.currentWidget() is getattr(self, "_control_center", None):
            self._hud_cam_stack.setCurrentWidget(self.hud)
        self._sync_cc_btn()

    def _sync_cc_btn(self, *_a) -> None:
        """Keep the dock's Control Centre and chess buttons in step with what
        the centre shows."""
        current = self._hud_cam_stack.currentWidget()
        for btn_name, page_name in (("_cc_btn", "_control_center"), ("_chess_btn", "_chess_panel")):
            btn = getattr(self, btn_name, None) if btn_name in self.__dict__ else None
            page = self.__dict__.get(page_name)
            if btn is None:
                continue
            on = page is not None and current is page
            if btn.isChecked() != on:
                btn.setChecked(on)

    # ── Chess ──────────────────────────────────────────────────────────────────
    def _set_chess(self, opened: bool) -> None:
        """Show the chess board where the core sits, or give the centre back."""
        panel = self.__dict__.get("_chess_panel")
        if opened:
            if panel is None:
                from gui.chess_panel import ChessPanel
                panel = self._chess_panel = ChessPanel(self._assistant_name, self._hud_cam_stack)
                panel.back_requested.connect(lambda: self._set_chess(False))
                panel.assistant_moved.connect(
                    lambda san: self._log.append_log(f"SYS: ♟ {self._assistant_name} oynadı: {san}"))
                self._hud_cam_stack.addWidget(panel)
                if self.__dict__.get("_control_center") is None:
                    self._hud_cam_stack.currentChanged.connect(self._sync_cc_btn)
            self._hud_cam_stack.setCurrentWidget(panel)
        elif panel is not None and self._hud_cam_stack.currentWidget() is panel:
            self._hud_cam_stack.setCurrentWidget(self.hud)
        self._sync_cc_btn()

    def _settings_for_apps(self, message: str) -> None:
        self._log.append_log(f"SYS: {message}")
        self._open_settings_page()
        page = getattr(self, "_settings_page", None)
        if page is not None and hasattr(page, "show_category"):
            page.show_category("Bağlantılar")

    def _talk_from_control_center(self) -> None:
        if self._muted:
            self._toggle_mute()
        if self._realtime_mode and not self._realtime_mic_permitted:
            self._log.append_log("SYS: Realtime yazılı komuta hazır; ses aktarımı motor ayarlarında kapalı.")
        else:
            self._log.append_log("SYS: Dinliyorum — konuşabilirsin.")

    def _check_config(self) -> bool:
        d = _read_full_config()
        if not d.get("os_system"):
            return False
        providers = d.get("providers") if isinstance(d.get("providers"), dict) else {}
        if str(providers.get("mode") or "").lower() == "realtime":
            try:
                from memory.config_manager import get_provider_config
                from providers.realtime_settings import PROVIDER_ID, validate_settings
                validate_settings(get_provider_config(PROVIDER_ID))
                return True
            except (ValueError, RuntimeError):
                return False
        # A Gemini key, or a choice to run without one: a local engine needs no key.
        return bool(d.get("gemini_api_key") or d.get("local_only")
                    or str(providers.get("mode") or "").lower() == "pipeline")

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 440
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def _on_setup_done(self, key: str, os_name: str):
        # Merged into the settings, never written over them. This used to replace
        # the whole file with these two keys, so re-entering a key after an
        # "API key invalid" error erased every other setting — the wake word, the
        # local engine, plugin credentials, the assistant's name.
        from memory.config_manager import update_config
        fields = {"os_system": os_name, "local_only": not key}
        if key:
            fields["gemini_api_key"] = key
        update_config(**fields)
        try:
            from core import gemini as _gemini
            _gemini.api_key(refresh=True)
        except Exception as _swallowed_exc:
            _swallowed(_swallowed_exc)
        if not key:
            QTimer.singleShot(400, self._open_providers)
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "FRIDAY") or "FRIDAY"
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")



