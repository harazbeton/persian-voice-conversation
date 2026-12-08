"""Update checking: compare the local install with the upstream repo sha.

The first check of an install without a manifest records the current remote
sha instead of reporting a false update. No network here.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import model_catalog  # noqa: E402
import model_installer  # noqa: E402

READY = {"ready": True, "files": {}, "bytes": 1, "path": "x"}
MISSING = {"ready": False, "files": {}, "bytes": 0, "path": "x"}


class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        model_installer._updates_cache = {}
        model_installer._updates_at = 0.0

    def tearDown(self):
        model_installer._updates_cache = {}
        model_installer._updates_at = 0.0

    def _run(self, installed, manifests, remote_sha):
        def read_manifest(model):
            return manifests.get(model["id"], {})

        with mock.patch.object(model_catalog, "installed", side_effect=installed), \
                mock.patch.object(model_installer, "_read_manifest", side_effect=read_manifest), \
                mock.patch.object(model_installer, "_write_manifest") as write, \
                mock.patch.object(
                    model_installer, "_repo_info",
                    return_value={"sha": remote_sha, "lastModified": "2026-12-04"},
                ):
            result = model_installer.check_updates(force=True)
        return result, write

    def test_new_remote_sha_is_an_update(self):
        result, _ = self._run(
            lambda m: READY,
            {model_catalog.KOCHIK: {"repo_sha": "old"}},
            "new",
        )
        self.assertTrue(result["models"][model_catalog.KOCHIK]["update"])
        self.assertEqual(result["models"][model_catalog.KOCHIK]["remote_sha"], "new")

    def test_same_sha_is_up_to_date(self):
        result, _ = self._run(
            lambda m: READY,
            {model_catalog.KOCHIK: {"repo_sha": "same"}},
            "same",
        )
        self.assertFalse(result["models"][model_catalog.KOCHIK]["update"])

    def test_first_check_records_the_manifest_instead_of_a_false_update(self):
        result, write = self._run(lambda m: READY, {}, "current")
        self.assertFalse(result["models"][model_catalog.KOCHIK]["update"])
        self.assertTrue(write.called)

    def test_missing_model_is_not_checked(self):
        result, _ = self._run(lambda m: MISSING, {}, "x")
        entry = result["models"][model_catalog.KOCHIK]
        self.assertFalse(entry["installed"])
        self.assertFalse(entry["update"])

    def test_cache_is_reused_unless_forced(self):
        with mock.patch.object(
            model_catalog, "installed", return_value=READY
        ), mock.patch.object(
            model_installer, "_read_manifest", return_value={"repo_sha": "s"}
        ), mock.patch.object(
            model_installer, "_repo_info",
            return_value={"sha": "s", "lastModified": "x"},
        ) as info:
            model_installer.check_updates(force=True)
            calls = info.call_count
            model_installer.check_updates(force=False)
        self.assertEqual(info.call_count, calls)


if __name__ == "__main__":
    unittest.main()
