"""Tests for the local model catalogue.

The catalogue is the single source of truth for which local STT models exist,
where their files live, and which one is active. These tests do not touch the
network or the real models folder.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import model_catalog  # noqa: E402

KOCHIK = model_catalog.KOCHIK
RIZEH = model_catalog.RIZEH


class CatalogTest(unittest.TestCase):
    def test_both_models_are_listed_with_distinct_dirs(self):
        ids = [m["id"] for m in model_catalog.all_models()]
        self.assertIn(KOCHIK, ids)
        self.assertIn(RIZEH, ids)
        dirs = [m["dir"] for m in model_catalog.all_models()]
        self.assertEqual(len(dirs), len(set(dirs)))

    def test_rizeh_is_tinyasr_gpl_and_small(self):
        model = model_catalog.get(RIZEH)
        self.assertEqual(model["runtime"], "tinyasr")
        self.assertEqual(model["license"], "GPL-3.0")
        self.assertLess(model["size_mb"], 50)
        self.assertTrue(model["streaming"])

    def test_unknown_model_is_none(self):
        self.assertIsNone(model_catalog.get("nope"))

    def test_active_model_defaults_and_falls_back(self):
        self.assertEqual(model_catalog.active_id({}), KOCHIK)
        self.assertEqual(
            model_catalog.active_id({"stt": {"local_model": "nope"}}), KOCHIK
        )
        self.assertEqual(
            model_catalog.active_id({"stt": {"local_model": RIZEH}}), RIZEH
        )

    def test_file_url_uses_hf_or_explicit_url(self):
        kochik = model_catalog.get(KOCHIK)
        url = model_catalog.file_url(kochik, "model.onnx")
        self.assertIn("Reza2kn/Shenava-Koochik-v1.0-sherpa-onnx", url)
        self.assertTrue(url.startswith("https://huggingface.co/"))

        rizeh = model_catalog.get(RIZEH)
        wasm = model_catalog.file_url(rizeh, "tinyasr.wasm")
        self.assertEqual(wasm, model_catalog.TINYASR_WASM_URL)

    def test_installed_checks_sizes_not_just_existence(self):
        model = model_catalog.get(KOCHIK)
        with mock.patch.object(model_catalog, "model_dir", return_value="X"), \
                mock.patch.object(
                    model_catalog.os.path, "exists", return_value=True
                ), mock.patch.object(
                    model_catalog.os.path, "getsize", return_value=10
                ):
            state = model_catalog.installed(model)
        self.assertFalse(state["ready"])
        self.assertEqual(len(state["files"]), 3)

    def test_describe_marks_the_active_model(self):
        cfg = {"stt": {"local_model": RIZEH}}
        with mock.patch.object(
            model_catalog, "installed",
            return_value={"ready": True, "files": {}, "bytes": 1, "path": "x"},
        ):
            items = model_catalog.describe(cfg)
        active = [m for m in items if m["active"]]
        self.assertEqual([m["id"] for m in active], [RIZEH])
        self.assertTrue(all(m["installed"] for m in items))

    def test_new_configs_default_to_koochik(self):
        import config_store

        self.assertEqual(
            config_store.DEFAULT_CONFIG["stt"]["local_model"], KOCHIK
        )


if __name__ == "__main__":
    unittest.main()
