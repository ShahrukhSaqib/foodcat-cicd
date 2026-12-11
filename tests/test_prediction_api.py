"""Exercise the prediction API through the existing Flask gateway."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import joblib

from foodcat.gateway import create_app

ARTIFACT_DIR = Path(__file__).resolve().parent.parent / "ml_artifacts"


class PredictionAPITests(TestCase):
    @classmethod
    def setUpClass(cls):
        training = joblib.load(ARTIFACT_DIR / "lime_artifacts.joblib")["Training Features"]
        cls.observation = training.loc[25130].to_dict()

    def setUp(self):
        self.app = create_app()
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.client = self.app.test_client()

    def test_predicts_delivery_time_for_saved_observation(self):
        response = self.client.post("/api/predict", json=self.observation)
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["model"], "LightGBM")
        self.assertAlmostEqual(result["predicted_delivery_time_minutes"], 29.043091, places=6)

    def test_reports_missing_features(self):
        features = self.observation.copy()
        del features["City"]
        response = self.client.post("/api/predict", json=features)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "Missing required features: City"})

    def test_reports_invalid_category(self):
        features = {**self.observation, "Weather_conditions": "Snow"}
        response = self.client.post("/api/predict", json=features)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Weather_conditions must be one of", response.get_json()["error"])

    def test_reports_invalid_numerical_values(self):
        for value, detail in (("4.6", "a real number"), (True, "a real number"),
                              (float("inf"), "finite"), (5.1, "between 2.5 and 5.0")):
            with self.subTest(value=value):
                features = {**self.observation, "Delivery_person_Ratings": value}
                response = self.client.post("/api/predict", json=features)
                self.assertEqual(response.status_code, 400)
                self.assertIn(f"Delivery_person_Ratings must be {detail}", response.get_json()["error"])

    def test_rejects_malformed_json(self):
        response = self.client.post("/api/predict", data='{"City":', content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("malformed JSON", response.get_json()["error"])

    def test_rejects_empty_request(self):
        for headers in ({}, {"content_type": "application/json"}):
            with self.subTest(headers=headers):
                response = self.client.post("/api/predict", **headers)
                self.assertEqual(response.status_code, 400)
                self.assertIn("JSON", response.get_json()["error"])

    def test_rejects_json_that_is_not_an_object(self):
        for body in ("null", "[]", '"City"'):
            with self.subTest(body=body):
                response = self.client.post("/api/predict", data=body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("JSON object", response.get_json()["error"])

    def test_hides_internal_inference_errors(self):
        with patch("foodcat.inference._PIPELINE.predict", side_effect=ValueError("Private model details")):
            with self.assertLogs(self.app.logger, level="ERROR"):
                response = self.client.post("/api/predict", json=self.observation)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"error": "Internal Server Error"})

    def test_existing_routes_still_work(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(b"Food Delivery Time Prediction", home.data)
        home.close()

        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json()["status"], "ok")

        version = self.client.get("/api/version")
        self.assertEqual(version.status_code, 200)
        self.assertIn("version", version.get_json())
