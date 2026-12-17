"""Regression tests with simulated hardware and an actual Qt event loop."""
import ctypes
from ctypes import wintypes
import unittest
from pathlib import Path
from unittest.mock import patch

from support import APP
from config import AppConfig
from gemini_live import LivePartial
from pipeline import Source, SpeechResult
from test_native_and_ui import FakeGuard
from ui_overlay import Overlay


class UIRegressionTests(unittest.TestCase):
    def setUp(self):
        self.window = Overlay(FakeGuard())
        self.addCleanup(self.window.prepare_shutdown)

    def test_unhandled_native_events_return_false_without_base_binding(self):
        self.assertEqual(self.window.nativeEvent(b"windows_generic_MSG", None), (False, 0))
        msg = wintypes.MSG()
        msg.message = 0x0081  # WM_NCCREATE during first winId realization
        self.assertEqual(self.window.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg)), (False, 0))

    def test_minimize_has_a_restore_path_and_does_not_close_the_app(self):
        self.window.show()
        closed, hidden = [], []
        self.window.shutdown_requested.connect(lambda: closed.append(True))
        self.window.local_hidden.connect(lambda: hidden.append(True))
        self.window.minimize_button.click()
        self.assertFalse(self.window.isVisible())
        self.assertFalse(closed)
        self.assertTrue(hidden)
        self.window.toggle_visibility()
        self.assertTrue(self.window.isVisible())


class ReviewGeometryRegressions(unittest.TestCase):
    def test_expanded_chat_stays_inside_available_screen(self):
        self._assert_expansion_visible(settings=False)

    def test_expanded_settings_stays_inside_available_screen(self):
        self._assert_expansion_visible(settings=True)

    def _assert_expansion_visible(self, settings):
        window = Overlay(guard=FakeGuard())
        self.addCleanup(window.prepare_shutdown)
        window.show()
        APP.processEvents()
        area = window.screen().availableGeometry()
        if area.width() < 520 or area.height() < 600:
            self.skipTest("Test requires room for the default HUD and expanded settings")
        window.move(area.right() - window.width() + 1, area.bottom() - window.height() + 1)
        if settings:
            window.toggle_settings()
        else:
            window.show_chat(True)
        APP.processEvents()
        self.assertTrue(area.contains(window.frameGeometry()),
                        f"Expanded HUD {window.frameGeometry().getRect()} exceeds {area.getRect()}")


class UITests(unittest.TestCase):
    def setUp(self):
        self.window = Overlay(FakeGuard())
        self.addCleanup(self.window.prepare_shutdown)
        self.window.show()
        APP.processEvents()

    def test_same_font_geometry_for_interim_and_final(self):
        w = self.window
        w.set_partial(LivePartial(1, Source.MIC, 'A stable caption.'))
        before = w.content.geometry(), w.size(), w.content.font().pointSize()
        w.add_result(SpeechResult('A stable caption.', Source.MIC, 1, 0, 0, 0))
        APP.processEvents()
        self.assertEqual(before, (w.content.geometry(), w.size(), w.content.font().pointSize()))
        self.assertEqual(w.content.accessibleDescription(), 'A stable caption.')
        self.assertFalse(w.meeting.partials)

    def test_hover_does_not_resize_or_move_caption(self):
        w = self.window
        before = w.content.geometry(), w.size()
        for hovered in (True, False, True):
            w._hovered = hovered
            w._keyboard_controls = False
            w._controls()
            APP.processEvents()
            self.assertEqual(before, (w.content.geometry(), w.size()))
            self.assertEqual(w.toolbar.isVisible(), hovered)

    def test_settings_roundtrip_fields_and_bounds(self):
        from settings_service import save_settings
        from ui_settings import SettingsPanel
        panel = SettingsPanel(AppConfig())
        saved = []
        panel.saved.connect(saved.append)
        panel.font_size.setValue(18)
        panel.caption_lines.setValue(3)
        panel.save()
        self.assertEqual(saved[0]['preferences']['caption_font_pt'], '18')
        with patch('settings_service.write_preferences'), patch('settings_service.settings_path', return_value=Path('/nonexistent/settings.json')):
            updated = save_settings(AppConfig(), saved[0])
        self.assertEqual(updated.caption_lines, 3)
        with self.assertRaises(ValueError):
            AppConfig(caption_font_pt=5)


if __name__ == "__main__":
    unittest.main()
