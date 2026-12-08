"""Tests for resumable downloads in model_installer._download.

Run from the package folder:
    python -m unittest tests.test_download_resume -v
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import model_installer  # noqa: E402


class DownloadResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dl_test_")
        self.dest = os.path.join(self.tmp, "model.onnx")

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_resp(self, body_iter, headers=None, status=200):
        """Build a mock urlopen response with iterable body."""
        resp = mock.MagicMock()
        resp.headers = headers or {"Content-Length": str(sum(len(b) for b in body_iter))}
        resp.status = status
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda s, *a: None
        resp.read = mock.MagicMock(side_effect=body_iter + [b""])
        return resp

    def test_full_download_once(self):
        body = [b"chunk1", b"chunk2", b"chunk3"]
        with mock.patch.object(
            model_installer.urllib.request, "urlopen", return_value=self._make_resp(body)
        ):
            got = model_installer._download("http://example.com/file", self.dest, min_size=5)
        self.assertEqual(got, 6 + 6 + 6)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"chunk1chunk2chunk3")

    def test_resume_after_partial(self):
        # First request returns first chunk
        body_first = [b"chunk1"]
        # Second request returns 206 with remaining chunks
        body_second = [b"chunk2", b"chunk3"]
        responses = [
            self._make_resp(body_first, {"Content-Length": "6"}),
            self._make_resp(body_second, {"Content-Length": "12"}, status=206),
        ]

        with mock.patch.object(
            model_installer.urllib.request, "urlopen", side_effect=responses
        ):
            got = model_installer._download("http://example.com/file", self.dest, min_size=18)

        self.assertEqual(got, 18)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"chunk1chunk2chunk3")

    def test_416_range_not_satisfiable_restarts(self):
        # Server returns 416 -> we delete .part and retry from zero
        body_fresh = [b"fullfile"]
        responses = [
            # First attempt: 416
            mock.MagicMock(
                **{
                    "status": 416,
                    "headers": {},
                    "read.return_value": b"",
                    "__enter__": lambda s: s,
                    "__exit__": lambda s, *a: None,
                }
            ),
            # Second attempt: 200 full file
            self._make_resp([b"fullfile"]),
        ]

        with mock.patch.object(
            model_installer.urllib.request, "urlopen", side_effect=responses
        ):
            got = model_installer._download("http://example.com/file", self.dest, min_size=8)

        self.assertEqual(got, 8)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"fullfile")

    def test_server_ignores_range_sends_200(self):
        # First request (with Range) -> server sends 200 whole file
        # Our code detects status != 206 and restarts from zero (offset=0)
        body_whole = [b"wholefile"]
        responses = [
            self._make_resp(body_whole, {"Content-Length": "9"}, status=200),
        ]

        with mock.patch.object(
            model_installer.urllib.request, "urlopen", side_effect=responses
        ):
            got = model_installer._download("http://example.com/file", self.dest, min_size=9)

        self.assertEqual(got, 9)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"wholefile")

    def test_progress_callback_receives_cumulative_bytes(self):
        calls = []
        body = [b"aaa", b"bbb", b"ccc"]

        def cb(got, total):
            calls.append((got, total))

        with mock.patch.object(
            model_installer.urllib.request, "urlopen", return_value=self._make_resp(body)
        ):
            model_installer._download("http://u", self.dest, min_size=0, progress_cb=cb)

        # Cumulative: 3, 6, 9
        self.assertEqual(calls[-1][0], 9)
        self.assertEqual(calls[-1][1], 9)


if __name__ == "__main__":
    unittest.main()
