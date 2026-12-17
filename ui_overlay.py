"""Compact QWidget HUD. Every native window is protected before being shown."""
from __future__ import annotations

from ctypes import wintypes

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from config import AppConfig
from meeting import Meeting
from pipeline import SpeechResult
from stealth_win32 import HOTKEY_ID, WM_HOTKEY, CaptureGuard, ProtectionError
from ui_captions import CaptionView
from ui_chat import ChatPanel
from ui_settings import SettingsPanel


def action_icon(kind: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    painter.setPen(QPen(QColor("#D1D1D6"), 1.35))
    if kind == "pause":
        painter.drawLine(5, 3, 5, 13)
        painter.drawLine(11, 3, 11, 13)
    elif kind == "play":
        path = QPainterPath()
        path.moveTo(4, 2)
        path.lineTo(13, 8)
        path.lineTo(4, 14)
        path.closeSubpath()
        painter.drawPath(path)
    elif kind == "close":
        painter.drawLine(4, 4, 12, 12)
        painter.drawLine(12, 4, 4, 12)
    elif kind == "minimize":
        painter.drawLine(3, 10, 13, 10)
    elif kind == "settings":
        painter.drawEllipse(QRectF(3, 3, 10, 10))
        painter.drawEllipse(QRectF(6, 6, 4, 4))
        painter.translate(8, 8)
        for _ in range(8):
            painter.drawLine(0, -7, 0, -5)
            painter.rotate(45)
    else:
        painter.end()
        raise ValueError("Unknown action icon.")
    painter.end()
    return QIcon(pixmap)


class Overlay(QWidget):
    reset_requested = pyqtSignal()
    pause_requested = pyqtSignal()
    shutdown_requested = pyqtSignal()
    protection_failed = pyqtSignal(str)
    settings_saved = pyqtSignal(object)
    settings_opened = pyqtSignal(bool)
    discover_models = pyqtSignal(object)
    local_hidden = pyqtSignal()

    def __init__(self, guard=None, config=None) -> None:
        super().__init__(flags=(Qt.WindowType.FramelessWindowHint
                               | Qt.WindowType.WindowStaysOnTopHint
                               | Qt.WindowType.Tool))
        self._armed = self._checking = self._failed = self._closing = False
        self._guard = guard if guard is not None else CaptureGuard()
        self.config = config or AppConfig()
        self.meeting = Meeting()
        self._settings_open = self._chat_open = self._reviewing = False
        self._error_text = ""
        self._hovered = self._keyboard_controls = False
        self._status_value = None
        self._drag_offset = None
        self.setWindowTitle("Meeting HUD")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.caption_font = QFont("Segoe UI", self.config.caption_font_pt)
        self.setFont(QFont("Segoe UI", 9))
        self.caption_height = max(52, QFontMetrics(self.caption_font).height() * self.config.caption_lines)
        self.setMinimumSize(520, self.caption_height + 64)
        self.resize(600, self.minimumHeight())
        self._live_height = self.height()
        self._chat_height = max(396, self.height() + 264)
        self.setStyleSheet("""
            QWidget { color: #F2F2F7; }
            QLabel { background: transparent; }
            QPushButton { background: transparent; border: none; border-radius: 5px;
                          padding: 4px 6px; color: #A9ACB7; }
            QPushButton:hover { background: rgba(255,255,255,20); color: #FFFFFF; }
            QPushButton:checked { background: rgba(255,255,255,24); color: #FFFFFF; }
            QPushButton#chat:checked { color: #8BDFFF; background: rgba(100,210,255,26); }
            QPushButton#follow { color: #8BDFFF; background: #21394B; }
            QPushButton#follow:hover { background: #2A5069; }
            QPushButton:disabled { color: #555963; }
            QTextEdit { background: transparent; border: none; color: #F2F2F7; }
            QScrollBar:vertical { background: transparent; width: 6px; margin: 0; }
            QScrollBar::handle:vertical { background: #414B60; border-radius: 1px; min-height: 12px; }
            QScrollBar::handle:vertical:disabled { background: transparent; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
            QSizeGrip { background: transparent; }
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 32, 12, 32)
        root.setSpacing(8)
        self.content = CaptionView(self.caption_font)
        self.content.reviewing.connect(self._set_reviewing)
        root.addWidget(self.content, 1)
        self.chat = ChatPanel(self.config, lambda: self.meeting.snapshot())
        self.chat.reset_requested.connect(self._reset_meeting)
        root.addWidget(self.chat, 2)
        self.chat.hide()
        self.settings_editor = SettingsPanel(self.config)
        self.settings_editor.saved.connect(self.settings_saved.emit)
        self.settings_editor.discover.connect(self.discover_models.emit)
        self.settings_panel = QScrollArea()
        self.settings_panel.setWidgetResizable(True)
        self.settings_panel.setWidget(self.settings_editor)
        self.settings_panel.setFrameShape(QScrollArea.Shape.NoFrame)
        self.settings_panel.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget {background: transparent;}")
        root.addWidget(self.settings_panel)
        self.settings_panel.hide()
        self.toolbar = QWidget(self)
        header = QHBoxLayout(self.toolbar)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(2)
        self.dot = QLabel("●")
        self.dot.setFixedWidth(10)
        header.addWidget(self.dot)
        self.live = QLabel("LOAD")
        self.live.setFont(QFont("Segoe UI", 8))
        header.addWidget(self.live)
        header.addSpacing(6)
        self.transcript_button = QPushButton("Live transcript")
        self.chat_button = QPushButton("Ask meeting")
        self.chat_button.setObjectName("chat")
        self._modes = QButtonGroup(self)
        for button in (self.transcript_button, self.chat_button):
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._modes.addButton(button)
            header.addWidget(button)
        self.transcript_button.setChecked(True)
        self.transcript_button.clicked.connect(lambda: self.show_chat(False))
        self.chat_button.clicked.connect(lambda: self.show_chat(True))
        self.follow_button = QPushButton("↓ Back to live")
        self.follow_button.setObjectName("follow")
        self.follow_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.follow_button.clicked.connect(self.content.follow)
        header.addWidget(self.follow_button)
        self.follow_button.hide()
        header.addStretch(1)
        def action(kind, label, slot):
            button = QPushButton()
            button.setFixedSize(25, 25)
            button.setIcon(action_icon(kind))
            button.setIconSize(QSize(14, 14))
            button.setAccessibleName(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            header.addWidget(button)
            return button
        self.pause_button = action("pause", "Pause capture", self.pause_requested.emit)
        self.settings_button = action("settings", "Models and appearance settings", self.toggle_settings)
        self.minimize_button = action("minimize", "Minimize to tray; Ctrl+Shift+H restores", self.minimize_local)
        self.close_button = action("close", "Close Meeting HUD", self.shutdown_requested.emit)
        self.notice = QLabel(self)
        self.notice.setFont(QFont("Segoe UI", 8))
        self.notice.setStyleSheet("color: #FFB3AB;")
        self.notice.hide()
        self.grip = QSizeGrip(self)
        self.grip.resize(13, 13)
        self.grip.hide()
        self.installEventFilter(self)
        for widget in self.findChildren(QWidget):
            widget.installEventFilter(self)
        self._shortcuts = []
        for key, slot in (("Ctrl+1", lambda: self.show_chat(False)),
                          ("Ctrl+2", lambda: self.show_chat(True)),
                          ("Escape", self._escape), ("Ctrl+,", self.toggle_settings)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)
        self.toolbar.hide()
        self.tray = QSystemTrayIcon(action_icon("settings"), self)
        self.tray.activated.connect(self._tray_activated)
        self._verify_timer = QTimer(self)
        self._verify_timer.setInterval(1000)
        self._verify_timer.timeout.connect(self._verify_protection)
        self.set_notice("Loading speech engine…")
        self.set_status("LOAD")

        try:
            self._guard.protect(int(self.winId()))
        except Exception:
            self._guard.close()
            raise
        self._armed = True
        self._verify_timer.start()
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.move(available.x() + (available.width() - self.width()) // 2,
                      available.bottom() - self.height() - 44)

    def _protect(self) -> bool:
        if self._closing or self._failed:
            return False
        if self._checking:
            return True
        self._checking = True
        try:
            self._guard.protect(int(self.winId()))
            return True
        except ProtectionError as exc:
            self._fail_protection(str(exc))
            return False
        finally:
            self._checking = False

    def _fail_protection(self, message: str) -> None:
        if not self._failed:
            self._failed = True
            self.hide()
            self._verify_timer.stop()
            self.protection_failed.emit(message)

    def _verify_protection(self) -> None:
        if self._closing or self._failed:
            return
        try:
            self._guard.verify(int(self.winId()))
        except ProtectionError as exc:
            self._fail_protection(str(exc))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._armed:
            self._protect()

    def event(self, event) -> bool:
        if (event.type() == QEvent.Type.WinIdChange
                and getattr(self, "_armed", False) and not self._checking):
            self._protect()
        return super().event(event)

    def nativeEvent(self, event_type, message):
        try:
            if message and bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self.toggle_visibility()
                    return True, 0
        except Exception:
            return False, 0
        # Do not call the SIP base fallback: this aborted on the user's Windows build.
        return False, 0

    def toggle_visibility(self) -> None:
        if self._failed or self._closing:
            return
        if self.isVisible():
            self.minimize_local()
        elif self._protect():
            self.show()
            self.raise_()

    def minimize_local(self):
        self.local_hidden.emit()
        self.hide()

    def restore_local(self):
        if self._protect():
            self.show()
            self.raise_()
            self.activateWindow()  # Best effort; Windows may deny foreground focus.

    def _set_reviewing(self, active):
        self._reviewing = active
        self.follow_button.setVisible(active and not self._settings_open)
        self._controls()

    def set_partial(self, item):
        if self._closing or self._failed:
            return
        self.meeting.update(item.source, item.text, interim=True)
        self.content.update_caption(draft=self._draft())

    def _draft(self):
        return "  ·  ".join(c.text for c in self.meeting.partials.values())

    def clear_partials(self):
        self.meeting.partials.clear()
        self.content.update_caption()

    def add_result(self, result: SpeechResult) -> None:
        if self._failed or self._closing:
            return
        caption = self.meeting.update(result.source, result.text)
        # A final must not disappear behind an older interim from the other source.
        if caption:
            self.content.update_caption(final=caption.text)
        else:
            self.content.update_caption(draft=self._draft())

    def _reset_meeting(self):
        self.chat.clear()
        self.reset_requested.emit()
        self.meeting = Meeting()
        self.content.clear()
        self.chat.input.setFocus()

    def _controls(self):
        focused = QApplication.focusWidget()
        keyboard = self._keyboard_controls and self.isActiveWindow() and focused is not None and self.isAncestorOf(focused)
        visible = (self._hovered or keyboard or self._settings_open or self._chat_open
                   or self._reviewing or bool(self._error_text) or self.live.text() == "PAUSED")
        self.toolbar.setVisible(visible)
        self.grip.setVisible(visible and not self._settings_open)

    def enterEvent(self, event):
        self._hovered = True
        self._controls()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._controls()
        super().leaveEvent(event)

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self._protect():
                self.show()
                self.raise_()

    def _escape(self):
        if self._settings_open:
            self.toggle_settings()
        elif self._chat_open:
            self.chat.cancel()
        else:
            self.content.follow()

    def toggle_settings(self):
        if not self._settings_open:
            self.chat.cancel()
            self._size_before_settings = self.size()
        self._settings_open = not self._settings_open
        self.settings_opened.emit(self._settings_open)
        size = QSize(max(600, self.width()), 600) if self._settings_open else self._size_before_settings
        self._layout_panels(size)

    def show_chat(self, opened):
        if self._settings_open:
            self.toggle_settings()
        if opened != self._chat_open:
            if opened:
                self._live_height = self.height()
            else:
                self._chat_height = self.height()
            self._chat_open = opened
            self.chat_button.setChecked(opened)
            self.transcript_button.setChecked(not opened)
            self._layout_panels(QSize(self.width(), self._chat_height if opened else self._live_height))
        if opened:
            self.chat.input.setFocus()
        else:
            self.content.follow()
            self.content.setFocus()

    def _layout_panels(self, size):
        bottom = self.geometry().bottom()
        settings = self._settings_open
        chat = self._chat_open and not settings
        self.settings_panel.setVisible(settings)
        self.chat.setVisible(chat)
        self.content.setVisible(not settings)
        self.content.setMaximumHeight(self.caption_height if chat else 16777215)
        self.content.setMinimumHeight(self.caption_height if chat else 0)
        self.pause_button.setVisible(not settings)
        self.follow_button.setVisible(self._reviewing and not settings)
        margin = 26 if self._error_text else 0
        self.layout().setContentsMargins(18, 12 if settings or chat else 32, 12, 32 + margin)
        minimum = 200 if settings else self.caption_height + (238 if chat else 64)
        self.setMinimumHeight(minimum + margin)
        self.layout().activate()
        self.resize(size)
        self._controls()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.resize(min(self.width(), area.width()), min(self.height(), area.height()))
            self.move(max(area.left(), min(self.x(), area.right() - self.width() + 1)),
                      max(area.top(), min(bottom, area.bottom()) - self.height() + 1))

    def set_status(self, status: str, paused: bool = False) -> None:
        if self._status_value == (status, paused):
            return
        self._status_value = (status, paused)
        self.live.setText(status)
        self._controls()
        color = {"LIVE": "#5BE3AE", "ERROR": "#FF978F", "PAUSED": "#ACB9CA"}.get(status, "#FFBC68")
        self.live.setStyleSheet(f"color: {color};")
        self.dot.setStyleSheet(f"color: {color};")
        self.pause_button.setIcon(action_icon("play" if paused else "pause"))
        self.pause_button.setAccessibleName("Resume capture" if paused else "Pause capture")
        self.content.set_placeholder({"PAUSED": "Paused", "LOAD": "Loading speech engine…",
                                      "LINK": "Connecting…", "ERROR": "Capture stopped"}.get(status, "Listening…"))

    def set_notice(self, text: str) -> None:
        self.live.setAccessibleName(text)

    def set_error(self, text):
        extra = 0 if self._error_text else 26
        self._error_text = text
        self.notice.setAccessibleName(text)
        self.settings_editor.message.setText(text)
        self.notice.show()
        if self._settings_open:
            self._size_before_settings.setHeight(self._size_before_settings.height() + extra)
        self._layout_panels(QSize(self.width(), self.height() + extra))
        self._position_controls()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            self._keyboard_controls = True
            self._controls()
        elif event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.WindowDeactivate):
            self._keyboard_controls = False
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            QTimer.singleShot(0, self._controls)
        if watched not in (self, self.dot, self.live, self.notice, self.content.viewport()):
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                return True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            return True
        if event.type() == QEvent.Type.MouseMove and self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            return True
        if event.type() == QEvent.Type.MouseButtonRelease and self._drag_offset is not None:
            self._drag_offset = None
            return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "grip"):
            self.grip.move(self.width() - 15, self.height() - 15)
            self._position_controls()

    def _position_controls(self):
        self.toolbar.setGeometry(14, self.height()-31, self.width()-32, 27)
        self.notice.setGeometry(18, self.height()-58, self.width()-36, 24)
        if self._error_text:
            self.notice.setText(self.notice.fontMetrics().elidedText(self._error_text, Qt.TextElideMode.ElideRight, max(0, self.width()-36)))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        painter.fillPath(path, QColor(20, 22, 29, 235))
        painter.setPen(QPen(QColor(255, 255, 255, 32), 1))
        painter.drawPath(path)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.shutdown_requested.emit()

    def prepare_shutdown(self) -> None:
        self._closing = True
        self.hide()
        self._verify_timer.stop()
        self.chat.clear()
        self.tray.hide()
        self._guard.close()
