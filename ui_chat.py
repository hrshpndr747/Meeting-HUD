"""Inline meeting questions inside the protected HUD window."""
from __future__ import annotations

from collections import deque

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from meeting import ACTIONS, DECISIONS, MAX_QUESTION, REPLAY, Question


class ChatPanel(QWidget):
    asked = pyqtSignal(object)
    cancelled = pyqtSignal()
    reset_requested = pyqtSignal()

    def __init__(self, config, snapshot):
        super().__init__()
        self.snapshot = snapshot
        self._turns = deque(maxlen=2)
        self._token = 0
        self._pending = ""
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("Meeting chat")
        title.setStyleSheet("color: #F5F7FC; font-weight: 600; font-size: 11pt;")
        head.addWidget(title)
        provider = config.chat_provider
        privacy = QLabel("Local · Ollama" if provider == "ollama" else
                         f"{provider.title()} · shares excerpts when you ask")
        privacy.setStyleSheet("color: #A4B3C7;")
        head.addWidget(privacy, 1)
        self.reset = QPushButton("New meeting")
        self.reset.clicked.connect(self._confirm_reset)
        self.confirm = QTimer(self, singleShot=True, interval=4000)
        self.confirm.timeout.connect(self._dismiss_reset)
        head.addWidget(self.reset)
        root.addLayout(head)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setAcceptRichText(False)
        self.log.setAccessibleName("Questions and answers")
        self.log.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.log.setPlaceholderText("Ask about a detail, a decision or something you missed.\nAnswers use this meeting’s captions.")
        self.log.setStyleSheet("QTextEdit { background: #1C212D; border-radius: 9px; padding: 6px; font-size: 11pt; }")
        self.log.setMinimumHeight(72)
        self.log.document().setMaximumBlockCount(48)
        root.addWidget(self.log, 1)
        prompts = QHBoxLayout()
        self.prompts = []
        for label, query in (("Catch up", REPLAY), ("Decisions", DECISIONS), ("Next steps", ACTIONS)):
            button = QPushButton(label)
            button.setObjectName("prompt")
            button.setAccessibleName(query)
            button.clicked.connect(lambda _, q=query: self.ask(q))
            prompts.addWidget(button)
            self.prompts.append(button)
        prompts.addStretch()
        root.addLayout(prompts)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setMaxLength(MAX_QUESTION)
        self.input.setPlaceholderText("Ask about this meeting…")
        self.input.setAccessibleName("Meeting question")
        self.input.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.input.returnPressed.connect(self._submit_input)
        self.input.textChanged.connect(self._update_send)
        self.send = QPushButton("Ask")
        self.send.setObjectName("send")
        self.send.setMinimumWidth(64)
        self.send.clicked.connect(self._send)
        row.addWidget(self.input, 1)
        row.addWidget(self.send)
        root.addLayout(row)
        self.setStyleSheet("""
            QLineEdit { color: #F3F7FF; background: #232A38; border: 1px solid #3C475C;
                        border-radius: 8px; padding: 7px 10px; font-size: 11pt; }
            QLineEdit:focus { border-color: #75CBFF; }
            QPushButton#prompt { background: #252E3E; color: #BCDAF6; padding: 5px 10px; }
            QPushButton#prompt:hover { background: #30465D; }
            QPushButton#send { background: #8BDFFF; color: #102337; font-weight: 600; padding: 8px; }
            QPushButton#send:hover { background: #B4EBFF; }
            QPushButton:disabled { background: #252B38; color: #7F8A9C; }
        """)
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_send()

    def _confirm_reset(self):
        if self.confirm.isActive():
            self._dismiss_reset()
            self.reset_requested.emit()
        else:
            self.reset.setText("Clear chat && captions?")
            self.confirm.start()

    def _dismiss_reset(self):
        self.reset.setText("New meeting")
        self.confirm.stop()

    def hideEvent(self, event):
        self._dismiss_reset()
        super().hideEvent(event)

    def _update_send(self):
        self.send.setEnabled(bool(self._pending or self.input.text().strip()))

    def _send(self):
        if self._pending:
            self.cancel()
        else:
            self._submit_input()

    def _submit_input(self):
        if not self._pending:
            self.ask(self.input.text())
            self.input.clear()

    def _busy(self, value):
        self.input.setReadOnly(value)
        self.send.setText("Stop" if value else "Ask")
        for button in self.prompts:
            button.setEnabled(not value)
        self._update_send()

    def ask(self, text):
        if self._pending or not text.strip():
            return
        self._dismiss_reset()
        self._token += 1
        self._pending = text.strip()[:MAX_QUESTION]
        self._busy(True)
        cursor = QTextCursor(self.log.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.log.document().isEmpty():
            cursor.insertBlock()
            cursor.insertBlock()
        style = QTextCharFormat()
        style.setForeground(QColor("#8BDFFF"))
        style.setFontWeight(QFont.Weight.DemiBold)
        cursor.insertText(self._pending, style)
        cursor.insertBlock()
        self._reply("Reading captions…", "#A4B3C7", force=True)
        self.asked.emit(Question(self._token, self._pending, self.snapshot(), tuple(self._turns)))

    def _reply(self, text, color="#F2F5FA", force=False):
        bar = self.log.verticalScrollBar()
        follow = force or bar.value() >= bar.maximum() - 2
        cursor = QTextCursor(self.log.document().lastBlock())
        cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        style = QTextCharFormat()
        style.setForeground(QColor(color))
        # Keep one block per reply, even when the provider emits multiple lines.
        cursor.insertText("\u2028".join(text.splitlines()), style)
        if follow:
            bar.setValue(bar.maximum())

    def partial(self, token, text):
        if token == self._token and self._pending:
            self._reply(text)

    def complete(self, token, answer, error):
        if token != self._token or not self._pending:
            return
        if error:
            self._reply((error + "\n\n" + answer).strip(), "#FFCA9F")
        else:
            self._reply(answer)
            if self._pending != REPLAY:
                self._turns.append((self._pending, answer))
        self._pending = ""
        self._busy(False)

    def cancel(self):
        if self._pending:
            self.cancelled.emit()
            self.complete(self._token, "", "Stopped.")

    def clear(self):
        self.cancel()
        self._turns.clear()
        self.log.clear()
        self.input.clear()
        self._dismiss_reset()
