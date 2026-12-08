"""Smoke tests for the chat page shell: both talk modes are wired.

These do not exercise the browser (no audio), but they catch the easy
regressions: the radio buttons disappearing, vad.js not being served, or the
page forgetting to load the new module before app.js.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402


class UiShellTest(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()

    def test_index_exposes_push_call_and_live_modes(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('value="push"', html)
        self.assertIn('value="call"', html)
        self.assertIn('value="live"', html)
        self.assertIn('id="call-state"', html)
        self.assertIn('id="perf"', html)
        self.assertIn('id="vad-preset"', html)
        # vad.js and live.js must load before app.js, otherwise their globals
        # (VoiceVad, LiveCall) are undefined when app.js wires the modes.
        self.assertLess(html.index("/static/vad.js"), html.index("/static/app.js"))
        self.assertLess(html.index("/static/live.js"), html.index("/static/app.js"))
        # The cut-in detector is wired the same way.
        self.assertLess(html.index("/static/barge.js"), html.index("/static/app.js"))
        # The acoustic (WebRTC) voice layer must load before app.js too.
        self.assertLess(html.index("/static/vad-acoustic.js"), html.index("/static/app.js"))

    def test_live_client_is_served(self):
        js = self.client.get("/static/live.js")
        self.assertEqual(js.status_code, 200)
        live_js = js.get_data(as_text=True)
        self.assertIn("window.LiveCall", live_js)
        self.assertIn("/ws/live", live_js)

    def test_settings_have_a_live_section(self):
        html = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('id="section-live"', html)
        self.assertIn('id="live-enabled"', html)
        self.assertIn('id="live-provider-list"', html)
        self.assertIn('id="live-model"', html)
        self.assertIn('id="live-voice"', html)
        self.assertIn('id="live-test"', html)
        self.assertIn('id="live-add-preset"', html)
        self.assertIn('id="live-add-btn"', html)

    def test_chat_page_has_live_level_indicators(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('id="live-level"', html)
        self.assertIn('id="live-rx"', html)

    def test_assets_are_served(self):
        vad = self.client.get("/static/vad.js")
        self.assertEqual(vad.status_code, 200)
        vad_js = vad.get_data(as_text=True)
        self.assertIn("VoiceVad", vad_js)
        self.assertIn("PRESETS", vad_js)
        self.assertIn("adopt", vad_js)

        barge = self.client.get("/static/barge.js")
        self.assertEqual(barge.status_code, 200)
        barge_js = barge.get_data(as_text=True)
        self.assertIn("VoiceBarge", barge_js)
        self.assertIn("minRms", barge_js)

        js = self.client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)
        app_js = js.get_data(as_text=True)
        self.assertIn("startCall", app_js)
        self.assertIn("updatePerf", app_js)
        self.assertIn("vadOptions", app_js)
        self.assertIn("cutIn", app_js)
        self.assertIn("turnAbort", app_js)
        self.assertIn("startAcoustic", app_js)

    def test_acoustic_vad_asset_and_model_are_served(self):
        js = self.client.get("/static/vad-acoustic.js")
        self.assertEqual(js.status_code, 200)
        body = js.get_data(as_text=True)
        self.assertIn("VoiceAcoustic", body)
        self.assertIn("/static/vendor/libfvad.wasm", body)

        # The wasm is vendored, so call mode keeps working offline.
        wasm = self.client.get("/static/vendor/libfvad.wasm")
        self.assertEqual(wasm.status_code, 200)
        self.assertEqual(wasm.data[:4], b"\x00asm")

    def test_settings_offer_local_api_and_auto_listening(self):
        html = self.client.get("/settings").get_data(as_text=True)
        # The fast local mode and the API-first "auto" mode must both stay
        # selectable for the listening stage.
        self.assertIn('name="listen-mode" value="local"', html)
        self.assertIn('name="listen-mode" value="api"', html)
        self.assertIn('name="listen-mode" value="auto"', html)
        self.assertIn('name="listen-mode" value="auto"> خودکار', html)
        self.assertNotIn("کیفیت (API اول)", html)

    def test_audio_cards_have_a_fallback_chain(self):
        html = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('id="stt-chain"', html)
        self.assertIn('id="tts-chain"', html)
        self.assertIn('id="stt-add-btn"', html)
        self.assertIn('id="tts-add-btn"', html)
        # The chain is an «خودکار»-only section, so both cards wrap it in a
        # togglable box with the same hook name as their mode panels.
        self.assertIn('data-chain-section="listen"', html)
        self.assertIn('data-chain-section="speak"', html)
        # Installs belong to the local-models section, not inside the cards.
        self.assertNotIn("نصب Shenava", html)
        self.assertNotIn('data-install="piper"', html)
        self.assertNotIn('data-install="ava"', html)

    def test_settings_offer_model_choice_and_update_check(self):
        html = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('id="local-models"', html)
        self.assertIn('id="check-updates"', html)
        self.assertIn('id="update-status"', html)

        js = self.client.get("/static/settings.js").get_data(as_text=True)
        self.assertIn("activateLocal", js)
        self.assertIn("checkModelUpdates", js)
        self.assertIn("local_models", js)
        # Ava cannot be installed on Python 3.13; the UI must show why and
        # must not offer an install button for it.
        self.assertIn("unavailable", js)
        self.assertIn("نصب‌شدنی نیست", js)


if __name__ == "__main__":
    unittest.main()
