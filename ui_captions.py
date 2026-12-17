"""A whole-line caption viewport. Qt shapes and wraps the text, including mixed scripts."""
from __future__ import annotations

from collections import deque

from PyQt6.QtCore import QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QTextLayout, QTextOption
from PyQt6.QtWidgets import QAbstractScrollArea


class CaptionView(QAbstractScrollArea):
    reviewing = pyqtSignal(bool)
    HISTORY = 500

    def __init__(self, font):
        super().__init__()
        self.setFont(font)
        self.setAccessibleName("Live transcript")
        self.setFrameShape(self.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.viewport().setAutoFillBackground(False)
        self._placeholder = "Listening…"
        self._history = deque()
        self._lines = []
        self._draft = ""
        self._draft_size = 0
        self._wrap_width = 0
        self._reviewing = False
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    def set_placeholder(self, text):
        if self._placeholder != text:
            self._placeholder = text
            if not self._lines:
                self._scrolled()

    def _wrap(self, text):
        layout = QTextLayout(text, self.font())
        options = QTextOption()
        options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        options.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.setTextOption(options)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1, self.viewport().width()))
            self._lines.append((layout, line.lineNumber()))
        layout.endLayout()
        return layout.lineCount()

    def update_caption(self, final="", draft=""):
        # Update only the tail. Scroll positions count wrapped lines, so a new
        # partial or a history eviction cannot move a reader through old text.
        if not final and self._draft == draft:
            return
        offset = self.verticalScrollBar().value()
        if self._draft_size:
            del self._lines[-self._draft_size:]
        if final:
            if len(self._history) == self.HISTORY:
                self._history.popleft()
                dropped = self._lines[0][0].lineCount()
                del self._lines[:dropped]
                offset -= dropped
            self._history.append(final)
            self._wrap(final)
        self._draft = draft
        self._draft_size = self._wrap(draft) if draft else 0
        self._set_range(offset)

    def clear(self):
        self._history.clear()
        self._lines.clear()
        self._draft = ""
        self._draft_size = 0
        self._set_range(0)

    def _set_range(self, offset):
        bar = self.verticalScrollBar()
        # In follow mode center the newest utterance, or its last complete
        # wrapped lines if the entire utterance is taller than the viewport.
        first = len(self._lines)
        height = 0
        if first:
            layout = self._lines[-1][0]
            for index in reversed(range(layout.lineCount())):
                height += layout.lineAt(index).height()
                if height > self.viewport().height() and first < len(self._lines):
                    break
                first -= 1
        bar.blockSignals(True)
        bar.setPageStep(max(1, self.viewport().height() // self.fontMetrics().height() - 1))
        bar.setRange(0, first)
        bar.setValue(offset if self._reviewing else first)
        bar.blockSignals(False)
        self._scrolled()

    def _scrolled(self):
        bar = self.verticalScrollBar()
        reviewing = bar.value() < bar.maximum()
        if reviewing != self._reviewing:
            self._reviewing = reviewing
            self.reviewing.emit(reviewing)
        self.setAccessibleDescription(self._lines[bar.value()][0].text() if self._lines else self._placeholder)
        self.viewport().update()

    def follow(self):
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        offset = self.verticalScrollBar().value()
        if self.viewport().width() != self._wrap_width:
            self._wrap_width = self.viewport().width()
            # Keep the same caption in sight when resizing during review.
            anchor = 0
            if self._reviewing:
                anchor = sum(i == 0 for _, i in self._lines[:offset + 1]) - 1
            self._lines.clear()
            for index, text in enumerate(self._history):
                if index == anchor:
                    offset = len(self._lines)
                self._wrap(text)
            self._draft_size = self._wrap(self._draft) if self._draft else 0
        self._set_range(offset)

    def visible_lines(self):
        height, lines = 0, []
        for index in range(self.verticalScrollBar().value(), len(self._lines)):
            layout, number = self._lines[index]
            line = layout.lineAt(number)
            if lines and height + line.height() > self.viewport().height():
                break
            lines.append((line, height))
            height += line.height()
        top = (self.viewport().height() - height) / 2
        return [(line, top + y) for line, y in lines]

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        if not self._lines:
            painter.setPen(QColor("#9FAAC0"))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)
            return
        painter.setPen(QColor("#CCD6E6" if self._reviewing else "#F5F7FC"))
        for line, top in self.visible_lines():
            line.draw(painter, QPointF(0, top))
