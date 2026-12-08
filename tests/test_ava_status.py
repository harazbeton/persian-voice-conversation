"""Ava stays honest about why it cannot be installed here.

The ava_tts 0.2.0 wheel pins numpy==1.26.4 and sentencepiece==0.2.0. Neither
has a wheel for Python 3.13, and this machine has no C compiler, so pip aborts
the whole install and Ava used to sit on "pending" with a useless message.
These tests lock the new behaviour: a clear reason and no 320 MB download.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ava_engine  # noqa: E402
import model_catalog  # noqa: E402
import model_installer  # noqa: E402
import tts  # noqa: E402

BLOCKED = {
    "weights": True,
    "runtime": False,
    "ready": False,
    "blocked": True,
    "reason": "Ava روی Python 3.13 نصب نمی‌شود.",
    "model_card": ava_engine.MODEL_CARD_URL,
}


class BlockerTest(unittest.TestCase):
    def test_python_312_is_allowed(self):
        self.assertEqual(ava_engine.install_blocker((3, 12)), "")

    def test_python_313_is_blocked_with_the_real_reason(self):
        reason = ava_engine.install_blocker((3, 13))
        self.assertIn("Python 3.13", reason)
        self.assertIn("numpy==1.26.4", reason)
        self.assertIn("sentencepiece==0.2.0", reason)
        self.assertIn("Python 3.12", reason)

    def test_status_reports_blocked_when_the_runtime_is_missing(self):
        with mock.patch.object(ava_engine.os.path, "exists", return_value=True), \
                mock.patch.object(
                    ava_engine.importlib.util, "find_spec", return_value=None
                ), mock.patch.object(
                    ava_engine, "install_blocker", return_value="دلیل"
                ):
            st = ava_engine.status()
        self.assertFalse(st["ready"])
        self.assertTrue(st["blocked"])
        self.assertEqual(st["reason"], "دلیل")

    def test_ready_status_has_no_blocker(self):
        with mock.patch.object(ava_engine.os.path, "exists", return_value=True), \
                mock.patch.object(
                    ava_engine.importlib.util, "find_spec", return_value=object()
                ):
            st = ava_engine.status()
        self.assertTrue(st["ready"])
        self.assertFalse(st["blocked"])
        self.assertEqual(st["reason"], "")


class InstallerTest(unittest.TestCase):
    def test_install_ava_marks_unavailable_and_downloads_nothing(self):
        with mock.patch.object(
            ava_engine, "install_blocker", return_value="دلیل روشن"
        ), mock.patch.object(model_installer, "_set_status") as status, \
                mock.patch.object(model_installer, "_download") as download:
            model_installer.install_ava()
        download.assert_not_called()
        status.assert_called_once()
        args = status.call_args[0]
        self.assertEqual(args[0], "ava")
        self.assertEqual(args[1], "unavailable")
        self.assertIn("دلیل روشن", args[2])

    def test_start_install_ava_refuses_fast(self):
        with mock.patch.object(
            ava_engine, "install_blocker", return_value="دلیل روشن"
        ), mock.patch.object(model_installer.threading, "Thread") as thread:
            with self.assertRaises(ValueError) as caught:
                model_installer.start_install("ava")
        self.assertIn("دلیل روشن", str(caught.exception))
        thread.assert_not_called()

    def test_refresh_status_from_disk_uses_the_blocker(self):
        with mock.patch.object(model_catalog, "all_models", return_value=[]), \
                mock.patch.object(
                    model_catalog, "active_id", return_value=model_catalog.KOCHIK
                ), mock.patch.object(
                    model_catalog, "get",
                    return_value={"id": model_catalog.KOCHIK, "name": "Koochik"},
                ), mock.patch.object(
                    model_catalog, "installed", return_value={"ready": True}
                ), mock.patch.object(
                    tts, "piper_status", return_value={"ready": True}
                ), mock.patch.object(
                    ava_engine, "status", return_value=BLOCKED
                ), mock.patch.object(model_installer, "_set_status") as status:
            model_installer.refresh_status_from_disk()

        ava_calls = [c for c in status.call_args_list if c[0][0] == "ava"]
        self.assertEqual(len(ava_calls), 1)
        self.assertEqual(ava_calls[0][0][1], "unavailable")
        self.assertIn("Python 3.13", ava_calls[0][0][2])


if __name__ == "__main__":
    unittest.main()
