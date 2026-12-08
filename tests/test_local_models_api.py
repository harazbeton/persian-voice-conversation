"""HTTP tests for picking a local STT model and checking upstream updates.

No network and no real model files: the catalogue and installer are mocked.
app.CFG is restored after each test so a selection never leaks.
"""

import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402
import model_catalog  # noqa: E402
import model_installer  # noqa: E402

READY = {"ready": True, "files": {}, "bytes": 1, "path": "x"}
MISSING = {"ready": False, "files": {"model.onnx": False}, "bytes": 0, "path": "x"}


class LocalModelApiTest(unittest.TestCase):
    def setUp(self):
        self._cfg = app.CFG
        app.CFG = copy.deepcopy(self._cfg)
        self.client = app.app.test_client()
        model_installer._updates_cache = {}
        model_installer._updates_at = 0.0

    def tearDown(self):
        app.CFG = self._cfg
        model_installer._updates_cache = {}
        model_installer._updates_at = 0.0

    def test_select_unknown_model_is_404(self):
        res = self.client.post("/api/models/local/select", json={"id": "nope"})
        self.assertEqual(res.status_code, 404)

    def test_select_missing_model_asks_for_install(self):
        with mock.patch.object(model_catalog, "installed", return_value=MISSING):
            res = self.client.post(
                "/api/models/local/select", json={"id": model_catalog.RIZEH}
            )
        self.assertEqual(res.status_code, 400)
        self.assertTrue(res.get_json()["needs_install"])

    def test_select_installed_model_saves_and_warms(self):
        class _NoThread:
            def __init__(self, target=None, daemon=None):
                self.target = target

            def start(self):
                pass

        with mock.patch.object(model_catalog, "installed", return_value=READY), \
                mock.patch.object(app.config_store, "save_config") as save, \
                mock.patch.object(app.stt, "reset_local") as reset, \
                mock.patch.object(app.threading, "Thread", _NoThread), \
                mock.patch.object(app.model_installer, "refresh_status_from_disk"):
            res = self.client.post(
                "/api/models/local/select", json={"id": model_catalog.RIZEH}
            )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["local_model"], model_catalog.RIZEH)
        self.assertEqual(app.CFG["stt"]["local_model"], model_catalog.RIZEH)
        save.assert_called_once()
        reset.assert_called_once()

    def test_check_updates_returns_installer_result(self):
        payload = {"checked_at": "now", "models": {model_catalog.KOCHIK: {"update": False}}}
        with mock.patch.object(
            model_installer, "check_updates", return_value=payload
        ) as check:
            res = self.client.post(
                "/api/models/local/check-updates", json={"force": True}
            )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()["ok"])
        check.assert_called_once_with(force=True)

    def test_check_updates_reports_failure_without_500(self):
        with mock.patch.object(
            model_installer, "check_updates", side_effect=OSError("offline")
        ):
            res = self.client.post("/api/models/local/check-updates", json={})
        self.assertEqual(res.status_code, 502)
        self.assertFalse(res.get_json()["ok"])

    def test_settings_exposes_local_models(self):
        with mock.patch.object(
            model_installer, "describe", return_value=[{"id": model_catalog.KOCHIK}]
        ):
            res = self.client.get("/api/settings")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.get_json()["local_models"], [{"id": model_catalog.KOCHIK}]
        )

    def test_install_accepts_a_model_id(self):
        with mock.patch.object(model_installer, "start_install") as start:
            res = self.client.post(
                "/api/models/install", json={"which": model_catalog.RIZEH}
            )
        self.assertEqual(res.status_code, 200)
        start.assert_called_once_with(model_catalog.RIZEH)


if __name__ == "__main__":
    unittest.main()
