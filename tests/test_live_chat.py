"""Qt and worker integration with simulated captions and deterministic responses."""
import asyncio
import json
from threading import Event
import unittest
from unittest.mock import AsyncMock, patch

from support import APP, wait_for
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest

from chat_stream import StreamCancelled, StreamError
from chat_worker import ChatWorker
from config import AppConfig
from gemini_live import LivePartial
from pipeline import Source, SpeechResult
from test_native_and_ui import FakeGuard
from ui_overlay import Overlay


def result(text):
    return SpeechResult(text, Source.SYSTEM, 1, .1, .3, 1)


class CaptionTests(unittest.TestCase):
    def make(self, **kwargs):
        w = Overlay(FakeGuard(), AppConfig(**kwargs))
        self.addCleanup(w.prepare_shutdown)
        w.show()
        APP.processEvents()
        return w

    def assert_centered(self, w, text):
        APP.processEvents()
        viewport = w.content.viewport()
        lines = w.content.visible_lines()
        self.assertGreaterEqual(len(lines), 1)
        top = lines[0][1]
        last, y = lines[-1]
        bottom = y + last.height()
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(bottom, viewport.height())
        self.assertAlmostEqual(top + bottom, viewport.height(), delta=1)
        if not w.chat.isVisible():
            center = viewport.mapTo(w, viewport.rect().center())
            self.assertAlmostEqual(center.y(), w.rect().center().y(), delta=1)
            self.assertAlmostEqual(center.x(), w.rect().center().x(), delta=1)
        for line, _ in lines:
            self.assertAlmostEqual(line.naturalTextRect().center().x(), viewport.width() / 2, delta=3)
        self.assertEqual(last.textStart() + last.textLength(), len(text.encode("utf-16-le")) // 2)

    def test_centering_after_long_calls_mixed_scripts_and_resizes(self):
        for size, count in [(11, 2), (15, 2), (22, 3)]:
            with self.subTest(size=size, count=count):
                w = self.make(caption_font_pt=size, caption_lines=count)
                for i in range(620):
                    w.add_result(result(f"Caption {i}"))
                for width in (520, 800, 585):
                    w.resize(width, w.height())
                    for text in ("Short sentence.", "Meeting का काम कब पूरा होगा?", "The revised deadline is " * 15 + "Friday."):
                        w.set_partial(LivePartial(1, Source.SYSTEM, text))
                        self.assert_centered(w, text)
                        w.add_result(result(text))
                        self.assert_centered(w, text)
                w.show_chat(True)
                self.assert_centered(w, text)
                w.show_chat(False)
                self.assert_centered(w, text)
                w.hide()

    def test_wheel_review_is_stable_during_partials_and_history_eviction(self):
        w = self.make()
        for i in range(w.content.HISTORY):
            w.add_result(result(f"Sentence {i}"))
        bar = w.content.verticalScrollBar()
        viewport = w.content.viewport()
        event = QWheelEvent(QPointF(4, 4), QPointF(4, 4), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.ScrollUpdate, False)
        APP.sendEvent(viewport, event)
        self.assertLess(bar.value(), bar.maximum())
        self.assertTrue(w.follow_button.isVisible())
        previous = w.content.accessibleDescription()
        for i in range(10):
            w.set_partial(LivePartial(1, Source.SYSTEM, "Pending " * (i+1)))
            w.add_result(result(f"New sentence {i}"))
            self.assertEqual(previous, w.content.accessibleDescription())
        w.resize(710, 190)
        APP.processEvents()
        self.assertEqual(previous, w.content.accessibleDescription())
        w.follow_button.click()
        self.assertEqual(w.content.accessibleDescription(), "New sentence 9")
        self.assertFalse(w.follow_button.isVisible())
        self.assertEqual(bar.value(), bar.maximum())
        bar.setValue(0)
        bar.setValue(bar.maximum())
        w.add_result(result("Latest"))
        self.assertEqual(w.content.accessibleDescription(), "Latest")

    def test_other_source_draft_cannot_hide_a_new_final(self):
        w = self.make()
        w.set_partial(LivePartial(1, Source.MIC, "Other"))
        w.add_result(result("Latest final"))
        self.assertEqual(w.content.accessibleDescription(), "Latest final")
        self.assertEqual(len(w.meeting.snapshot()), 2)

    def test_interim_only_shapes_the_revised_text(self):
        w = self.make()
        for i in range(300):
            w.add_result(result(f"Caption {i}"))
        with patch.object(w.content, "_wrap", wraps=w.content._wrap) as wrap:
            w.set_partial(LivePartial(1, Source.MIC, "New draft"))
            wrap.assert_called_once_with("New draft")


class ChatInteractionTests(unittest.TestCase):
    def setUp(self):
        self.w = Overlay(FakeGuard())
        self.w.show()
        self.w.show_chat(True)
        self.chat = self.w.chat
        APP.processEvents()
        self.stream = AsyncMock()
        self.worker = ChatWorker(AppConfig(), self.stream)
        self.chat.asked.connect(self.worker.submit)
        self.chat.cancelled.connect(self.worker.cancel)
        self.worker.partial.connect(self.chat.partial)
        self.worker.finished_answer.connect(self.chat.complete)
        self.worker.start()

    def tearDown(self):
        self.w.prepare_shutdown()
        self.worker.request_stop()
        self.assertTrue(self.worker.wait(3000))
        APP.processEvents()
        self.stream.close.assert_awaited_once()

    def test_replay_needs_no_network_even_when_empty(self):
        self.chat.prompts[0].click()
        wait_for(lambda: "No captions" in self.chat.log.toPlainText())
        self.w.add_result(result("Follow up tomorrow"))
        self.chat.prompts[0].click()
        wait_for(lambda: "Follow up tomorrow" in self.chat.log.toPlainText())
        self.stream.answer.assert_not_awaited()

    def test_older_evidence_appears_while_waiting_and_new_speech_feeds_the_follow_up(self):
        gate = Event()
        self.w.add_result(result("Orchid ships Friday."))
        for i in range(750):
            self.w.add_result(result(f"An unrelated discussion {i}"))
        async def streaming(prompt, cancelled, publish):
            while not gate.is_set():
                if cancelled():
                    raise StreamCancelled()
                await asyncio.sleep(.01)
            publish("Friday")
            await asyncio.sleep(.06)
            return "Friday [00:00]"
        self.stream.answer.side_effect = streaming
        self.chat.input.setText("When will Orchid ship?")
        QTest.keyClick(self.chat.input, Qt.Key.Key_Return)
        wait_for(lambda: "Orchid ships Friday" in self.chat.log.toPlainText())
        self.assertEqual(self.chat.send.text(), "Stop")
        self.w.show_chat(False)
        self.w.add_result(result("Raj will review it."))
        self.assertEqual(self.w.content.accessibleDescription(), "Raj will review it.")
        gate.set()
        wait_for(lambda: "Friday [00:00]" in self.chat.log.toPlainText())
        self.w.show_chat(True)
        self.chat.ask("Who reviews it?")
        wait_for(lambda: self.chat.send.text() == "Ask")
        first, second = [json.loads(call.args[0]) for call in self.stream.answer.await_args_list]
        self.assertNotIn("Raj", str(first))
        self.assertIn("Raj", str(second["excerpts"]))
        self.assertEqual(second["previous_turns"][0]["answer"], "Friday [00:00]")

    def test_new_meeting_cancels_stale_results_and_clears_all_context(self):
        self.w.add_result(result("Old secret"))
        async def stalled(prompt, cancelled, publish):
            while not cancelled():
                await asyncio.sleep(.01)
            raise StreamCancelled()
        self.stream.answer.side_effect = stalled
        self.chat.ask("What was the secret?")
        wait_for(lambda: self.stream.answer.await_count == 1)
        self.chat.reset.click()
        self.assertTrue(self.w.meeting.snapshot())
        self.chat.reset.click()
        self.assertFalse(self.w.meeting.snapshot())
        self.assertFalse(self.chat.log.toPlainText())
        self.w.add_result(result("New topic"))
        self.chat.prompts[0].click()
        self.chat.partial(1, "Stale draft")
        self.chat.complete(1, "Stale answer", "")
        wait_for(lambda: "New topic" in self.chat.log.toPlainText())
        self.assertNotIn("Stale", self.chat.log.toPlainText())
        self.assertNotIn("Old secret", self.chat.log.toPlainText())

    def test_provider_failure_shows_only_plain_matching_captions_and_allows_retry(self):
        self.w.add_result(result("The <b>invoice</b> is ready."))
        self.stream.answer.side_effect = StreamError("Model unavailable")
        self.chat.ask("Which invoice?")
        wait_for(lambda: "Model unavailable" in self.chat.log.toPlainText())
        self.assertIn("<b>invoice</b>", self.chat.log.toPlainText())
        self.assertFalse(self.chat.input.isReadOnly())
        self.stream.answer.side_effect = None
        self.stream.answer.return_value = "The invoice is ready"
        self.chat.ask("Try again")
        wait_for(lambda: "The invoice is ready" in self.chat.log.toPlainText())
        self.assertFalse(json.loads(self.stream.answer.await_args.args[0])["previous_turns"])
