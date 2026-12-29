from _support import TEMP
import unittest
from unittest.mock import patch
from flask import Flask
from config import LLMSettings
from backend.routes.settings_routes import bp


class APISettingsTests(unittest.TestCase):
    def setUp(self):
        self.path = TEMP / "settings.env"
        self.path.write_text("LLM_API_KEY=unit-test-placeholder\nLLM_BASE_URL=https://api.deepseek.com\nLLM_MODEL=deepseek-chat\n", encoding="utf-8")
        self.settings = LLMSettings(self.path, environment={})

    def test_secret_is_not_in_public_settings(self):
        self.assertNotIn("api_key", self.settings.public())
        self.assertNotIn("unit-test-placeholder", str(self.settings.public()))

    def test_blank_key_retains_existing_value(self):
        self.settings.update({"api_key": "", "model": "example-model"})
        self.assertEqual(self.settings.snapshot()["api_key"], "unit-test-placeholder")

    def test_new_endpoint_requires_confirmation(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.settings.update({"base_url": "https://other.example/v1"})
        self.assertEqual(self.path.read_bytes(), before)
        self.settings.update({"base_url": "https://other.example/v1", "confirm_endpoint": True})
        self.assertEqual(self.settings.snapshot()["base_url"], "https://other.example/v1")

    def test_plain_http_allowed_only_for_local_service(self):
        self.assertEqual(self.settings.validate_url("http://127.0.0.1:9000/v1"), "http://127.0.0.1:9000/v1")
        with self.assertRaises(ValueError):
            self.settings.validate_url("http://remote.example/v1")

    def test_query_credentials_and_invalid_model_are_rejected(self):
        for address in ("https://user:password@example.com", "https://example.com?key=value", "https://example.com#fragment"):
            with self.assertRaises(ValueError):
                self.settings.validate_url(address)
        with self.assertRaises(ValueError):
            self.settings.validate_model("invalid model\n")

    def test_environment_control_is_not_silently_overwritten(self):
        settings = LLMSettings(self.path, environment={"LLM_API_KEY": "unit-test-system"})
        with self.assertRaises(ValueError):
            settings.update({"api_key": "unit-test-new"})
        self.assertEqual(settings.public()["locked_fields"], ["api_key"])

    def test_blueprint_returns_only_public_fields(self):
        app = Flask(__name__); app.register_blueprint(bp)
        with patch("backend.routes.settings_routes.get_public_llm_config", side_effect=self.settings.public):
            response = app.test_client().get("/api/settings/llm")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("unit-test-placeholder", response.get_data(as_text=True))

    def test_cross_site_settings_write_is_rejected(self):
        app = Flask(__name__); app.register_blueprint(bp)
        response = app.test_client().put("/api/settings/llm", json={"model": "example"}, headers={"Origin": "https://other.example"})
        self.assertEqual(response.status_code, 403)
