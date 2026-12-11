"""Verify serialization and error handling for the Flask LIME endpoint."""

import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np
import pandas as pd

from foodcat.gateway import create_app
from foodcat.inference import _FEATURES

PRIVATE_REFERENCE = Path(__file__).resolve().parent.parent / "data" / "foodcat-held-out-verification.json"

DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}


class LimeAPITests(TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.client = self.app.test_client()

    def post_lime(self, features):
        return self.client.post("/api/explain/lime", json=features)

    def test_repeatability_order_and_prediction_endpoint(self):
        prediction = self.client.post("/api/predict", json=DEMO_DELIVERY)
        first = self.post_lime(DEMO_DELIVERY)
        second = self.post_lime(DEMO_DELIVERY)
        self.assertEqual((prediction.status_code, first.status_code, second.status_code), (200, 200, 200))
        response = first.get_json()
        self.assertEqual(response, second.get_json())
        self.assertEqual(set(response), {
            "black_box_prediction_minutes", "surrogate_prediction_minutes", "fidelity", "coefficients",
        })
        coefficients = response["coefficients"]
        self.assertEqual([item["feature"] for item in coefficients], list(_FEATURES))
        self.assertTrue(all(type(item["coefficient"]) is float for item in coefficients))
        self.assertEqual(prediction.get_json(), {
            "predicted_delivery_time_minutes": response["black_box_prediction_minutes"], "model": "LightGBM",
        })

    @skipUnless(PRIVATE_REFERENCE.is_file(), "Local held-out verification export is unavailable")
    def test_matches_all_five_notebook_explanations(self):
        observations = json.loads(PRIVATE_REFERENCE.read_text(encoding="utf-8"))["observations"]
        self.assertEqual(len(observations), 5)
        for row in observations:
            with self.subTest(observation=row["observation"]):
                response = self.post_lime(row["features"])
                self.assertEqual(response.status_code, 200)
                actual = response.get_json()
                for key, reference in (
                    ("black_box_prediction_minutes", "Black-box Prediction"),
                    ("surrogate_prediction_minutes", "LIME Surrogate Prediction"),
                    ("fidelity", "LIME Fidelity"),
                ):
                    self.assertIs(type(actual[key]), float)
                    self.assertAlmostEqual(actual[key], float(row["recorded"][reference]), delta=1e-12)

                expected = row["feature_explanations"]
                self.assertEqual([item["feature"] for item in actual["coefficients"]], list(expected))
                values = [item["coefficient"] for item in actual["coefficients"]]
                expected_values = [float(item["LIME Coefficient"]) for item in expected.values()]
                np.testing.assert_allclose(values, expected_values, rtol=0, atol=1e-12)
                np.testing.assert_array_equal(np.sign(values), np.sign(expected_values))

    def test_missing_feature_returns_field_error(self):
        features = {name: value for name, value in DEMO_DELIVERY.items() if name != "City"}
        response = self.post_lime(features)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "Missing required features: City"})

    def test_invalid_feature_values_return_field_errors(self):
        for name, value, message in (
            ("Weather_conditions", "Snow", "must be one of"),
            ("Order_hour", "17", "must be a real number"),
            ("distance_km", float("inf"), "must be finite"),
            ("Pickup_delay", 16, "must be between"),
        ):
            with self.subTest(feature=name):
                response = self.post_lime({**DEMO_DELIVERY, name: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(f"{name} {message}", response.get_json()["error"])

    def test_malformed_and_empty_json_return_client_errors(self):
        for data in ('{"City":', ""):
            with self.subTest(data=data):
                response = self.client.post("/api/explain/lime", data=data, content_type="application/json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("malformed JSON", response.get_json()["error"])

    def test_non_object_or_non_json_payload_returns_client_error(self):
        for body, content_type in (("[]", "application/json"), ("null", "application/json"), ("City", "text/plain")):
            with self.subTest(body=body):
                response = self.client.post("/api/explain/lime", data=body, content_type=content_type)
                self.assertEqual(response.status_code, 400)
                self.assertIn("JSON object", response.get_json()["error"])

    def test_internal_errors_are_generic(self):
        with patch("foodcat.lime_explanation.explain_lime", side_effect=ValueError("private details")):
            with self.assertLogs(self.app.logger, level="ERROR"):
                response = self.post_lime(DEMO_DELIVERY)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"error": "Internal Server Error"})

    def test_undefined_fidelity_is_serialized_as_json_null(self):
        output = {
            "Black-box Prediction": np.float64(20),
            "Surrogate Prediction": np.float64(20),
            "Fidelity": np.float64(np.nan),
            "Coefficients": pd.Series(0.0, index=_FEATURES),
        }
        with patch("foodcat.lime_explanation.explain_lime", return_value=output):
            response = self.post_lime(DEMO_DELIVERY)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()["fidelity"])
        self.assertNotIn(b"NaN", response.data)
