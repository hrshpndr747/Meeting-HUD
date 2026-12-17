"""A cancellable chat queue independent of the audio pipeline and its epochs."""
from __future__ import annotations

import asyncio
import time
from queue import Queue
from threading import Event

from PyQt6.QtCore import QThread, pyqtSignal

from chat_stream import ChatStream, StreamCancelled, StreamError
from latency_metrics import metric
from meeting import Question, prompt_for, ranked_matches, replay, terms
from pipeline import put_latest


class ChatWorker(QThread):
    partial = pyqtSignal(int, str)
    finished_answer = pyqtSignal(int, str, str)

    def __init__(self, config, stream=None):
        super().__init__()
        self.setObjectName("meeting-chat")
        self.stream = stream or ChatStream(config)
        self.provider = config.chat_provider
        self.jobs = Queue(maxsize=1)
        self.cancelled = Event()

    def submit(self, question: Question):
        self.cancel()
        self.cancelled = Event()
        put_latest(self.jobs, (question, self.cancelled))

    def cancel(self):
        self.cancelled.set()

    def request_stop(self):
        self.cancel()
        put_latest(self.jobs, None)

    def run(self):
        with asyncio.Runner() as runner:
            try:
                while (job := self.jobs.get()) is not None:
                    question, cancelled = job
                    if not cancelled.is_set():
                        runner.run(self._answer(question, cancelled))
                    del job, question
            finally:
                runner.run(self.stream.close())

    async def _answer(self, question, cancelled):
        token = question.token
        last_paint = None
        evidence = ""
        error = ""
        info = {"request_id": token}

        def record(event):
            metric(event, **info, elapsed_ms=(time.monotonic() - question.started) * 1000)

        def publish(text):
            nonlocal last_paint
            if cancelled.is_set():
                raise StreamCancelled()
            now = time.monotonic()
            if last_paint is None:
                record("chat_first_text")
            if last_paint is None or now - last_paint >= .035:
                self.partial.emit(token, text)
                last_paint = now

        record("chat_requested")
        try:
            answer = replay(question)
            if answer is not None:
                if not cancelled.is_set():
                    record("chat_replay")
                    self.finished_answer.emit(token, answer, "")
                return
            matches = ranked_matches(question)
            if matches and not cancelled.is_set():
                keywords = terms(question.text)
                lines = [question.captions[i].line(keywords=keywords) for i in sorted(matches[:3])]
                evidence = "Matching captions\n" + "\n".join(lines)
                self.partial.emit(token, evidence + "\nPreparing answer…")
                record("chat_matches")
            prompt = prompt_for(question, matches, 1800 if self.provider == "ollama" else 10000)
            answer = await self.stream.answer(prompt, cancelled.is_set, publish)
            if last_paint is None:
                record("chat_first_text")
        except StreamCancelled:
            record("chat_cancelled")
            return
        except Exception as exc:
            # Never expose provider bodies, keys, or an incomplete model answer.
            error = str(exc) if isinstance(exc, StreamError) else "Chat failed. Check the chat model in Settings."
            answer = evidence
        if not cancelled.is_set():
            record("chat_failed" if error else "chat_completed")
            self.finished_answer.emit(token, answer, error)
