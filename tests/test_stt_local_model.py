"""The listening stage must follow the selected local model.

Koochik runs through sherpa-onnx; Rizeh v1.5 through the tinyasr Node
sidecar. These tests check the dispatch without loading either model.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import model_catalog  # noqa: E402
import stt  # noqa: E402

KOCHIK = model_catalog.KOCHIK
RIZEH = model_catalog.RIZEH


class DispatchTest(unittest.TestCase):
    def test_rizeh_uses_the_sidecar(self):
        fake = mock.Mock()
        fake.transcribe.return_value = "سلام"
        with mock.patch.object(stt, "_get_rizeh", return_value=fake) as get:
            text = stt.transcribe_local("x.wav", {"stt": {"local_model": RIZEH}})
        self.assertEqual(text, "سلام")
        get.assert_called_once()

    def test_koochik_uses_sherpa(self):
        stream = mock.Mock()
        stream.result.text = "سلام دنیا"
        recognizer = mock.Mock()
        recognizer.create_stream.return_value = stream
        with mock.patch.object(stt, "_get_recognizer", return_value=recognizer), \
                mock.patch.object(stt, "_load_mono_16k", return_value=[0.0]):
            text = stt.transcribe_local("x.wav", {"stt": {"local_model": KOCHIK}})
        self.assertEqual(text, "سلام دنیا")
        recognizer.decode_stream.assert_called_once_with(stream)

    def test_unknown_selection_falls_back_to_koochik(self):
        stream = mock.Mock()
        stream.result.text = "سلام"
        recognizer = mock.Mock()
        recognizer.create_stream.return_value = stream
        with mock.patch.object(stt, "_get_recognizer", return_value=recognizer), \
                mock.patch.object(stt, "_load_mono_16k", return_value=[0.0]):
            stt.transcribe_local("x.wav", {"stt": {"local_model": "gone"}})
        recognizer.decode_stream.assert_called_once()

    def test_status_reports_the_active_model(self):
        ready = {"ready": True, "files": {"a": True}, "bytes": 1, "path": "x"}
        with mock.patch.object(model_catalog, "installed", return_value=ready):
            status = stt.shenava_status(cfg={"stt": {"local_model": RIZEH}})
        self.assertTrue(status["ready"])
        self.assertEqual(status["model"], RIZEH)
        self.assertEqual(status["runtime"], "tinyasr")

    def test_reset_local_drops_both_engines(self):
        stt._RECOGNIZER = object()
        sidecar = mock.Mock()
        stt._RIZEH = sidecar
        stt.reset_local()
        sidecar.close.assert_called_once()
        self.assertIsNone(stt._RECOGNIZER)
        self.assertIsNone(stt._RIZEH)


if __name__ == "__main__":
    unittest.main()
