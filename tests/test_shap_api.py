"""Test the SHAP API with recorded or controlled results, without replaying coalitions."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np
import pandas as pd

from foodcat.gateway import create_app
from foodcat.inference import _FEATURES

PRIVATE_REFERENCE = Path(__file__).resolve().parent.parent / "data" / "foodcat-held-out-verification.json"
SHAP_ROUTE = "/api/explain/shap"
DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}
METRICS = {
    "black_box_prediction_minutes": "Black-box Prediction",
    "baseline_minutes": "Baseline",
    "reconstructed_prediction_minutes": "Reconstructed Prediction",
    "reconstruction_error_minutes": "Reconstruction Error",
}


def demo_result():
    values = pd.Series([1.234567890123456, -0.5] + [0.0] * 14, index=_FEATURES, dtype=np.float64)
    baseline = np.float64(26.821156372839162)
    prediction = baseline + values.sum()
    return {
        "Black-box Prediction": prediction,
        "Baseline": baseline,
        "Reconstructed Prediction": prediction,
        "Reconstruction Error": np.float64(0),
        "SHAP Values": values,
    }


class ShapAPITests(TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        self.client = self.app.test_client()

    def assert_serialized(self, response, expected):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = response.get_json()
        self.assertEqual(set(result), set(METRICS) | {"shap_values"})
        for key, output in METRICS.items():
            self.assertIs(type(result[key]), float)
            self.assertEqual(result[key], float(expected[output]))

        entries = result["shap_values"]
        self.assertEqual([entry["feature"] for entry in entries], list(_FEATURES))
        self.assertTrue(all(set(entry) == {"feature", "value"} and type(entry["value"]) is float for entry in entries))
        values = [entry["value"] for entry in entries]
        np.testing.assert_array_equal(values, expected["SHAP Values"].to_numpy())
        np.testing.assert_array_equal(np.sign(values), np.sign(expected["SHAP Values"].to_numpy()))

    def test_serializes_native_numbers_in_feature_order(self):
        expected = demo_result()
        with patch("foodcat.shap_explanation.explain_shap", return_value=expected) as explain:
            response = self.client.post(SHAP_ROUTE, json=DEMO_DELIVERY)
        explain.assert_called_once_with(DEMO_DELIVERY)
        self.assert_serialized(response, expected)

    @skipUnless(PRIVATE_REFERENCE.is_file(), "Local held-out verification export is unavailable")
    def test_serializes_all_five_recorded_explanations(self):
        observations = json.loads(PRIVATE_REFERENCE.read_text(encoding="utf-8"))["observations"]
        self.assertEqual(len(observations), 5)
        for row in observations:
            with self.subTest(observation=row["observation"]):
                recorded = row["recorded"]
                expected = {
                    "Black-box Prediction": np.float64(recorded["Black-box Prediction"]),
                    "Baseline": np.float64(recorded["SHAP Baseline"]),
                    "Reconstructed Prediction": np.float64(recorded["SHAP Reconstructed Prediction"]),
                    "Reconstruction Error": np.float64(recorded["SHAP Reconstruction Error"]),
                    "SHAP Values": pd.Series({
                        feature: float(entry["SHAP Value"])
                        for feature, entry in row["feature_explanations"].items()
                    }),
                }
                with patch("foodcat.shap_explanation.explain_shap", return_value=expected):
                    response = self.client.post(SHAP_ROUTE, json=row["features"])
                self.assert_serialized(response, expected)

    def test_rejects_missing_and_invalid_features_before_explaining(self):
        missing = {key: value for key, value in DEMO_DELIVERY.items() if key != "City"}
        with patch("foodcat.shap_explanation.explain_shap") as explain:
            for features, message in (
                (missing, "Missing required features: City"),
                ({**DEMO_DELIVERY, "Weather_conditions": "Snow"}, "Weather_conditions must be one of"),
                ({**DEMO_DELIVERY, "Order_hour": "17"}, "Order_hour must be a real number"),
                ({**DEMO_DELIVERY, "distance_km": float("inf")}, "distance_km must be finite"),
                ({**DEMO_DELIVERY, "Pickup_delay": 16}, "Pickup_delay must be between"),
            ):
                with self.subTest(message=message):
                    response = self.client.post(SHAP_ROUTE, json=features)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(message, response.get_json()["error"])
            explain.assert_not_called()

    def test_rejects_malformed_empty_and_non_object_requests(self):
        for data, content_type, message in (
            ('{"City":', "application/json", "malformed JSON"),
            ("", "application/json", "empty"),
            ("null", "application/json", "JSON object"),
            ("[]", "application/json", "JSON object"),
            ("City", "text/plain", "JSON object"),
        ):
            with self.subTest(data=data):
                response = self.client.post(SHAP_ROUTE, data=data, content_type=content_type)
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.get_json()["error"])

    def test_internal_error_is_generic_and_releases_slot(self):
        expected = demo_result()
        with patch("foodcat.shap_explanation.explain_shap", side_effect=[ValueError("private details"), expected]):
            with self.assertLogs(self.app.logger, level="ERROR"):
                failure = self.client.post(SHAP_ROUTE, json=DEMO_DELIVERY)
            recovered = self.client.post(SHAP_ROUTE, json=DEMO_DELIVERY)
        self.assertEqual(failure.status_code, 500)
        self.assertEqual(failure.get_json(), {"error": "Internal Server Error"})
        self.assert_serialized(recovered, expected)

    def test_non_finite_outputs_return_generic_error(self):
        expected = demo_result()
        expected["SHAP Values"].iloc[0] = np.inf
        with patch("foodcat.shap_explanation.explain_shap", return_value=expected):
            with self.assertLogs(self.app.logger, level="ERROR"):
                response = self.client.post(SHAP_ROUTE, json=DEMO_DELIVERY)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.get_json(), {"error": "Internal Server Error"})

    def test_production_shap_rate_limit_is_shared_and_only_counts_valid_requests(self):
        with (
            patch.dict("os.environ", {"FOODCAT_SHAP_INTERVAL_SECONDS": "90"}),
            patch("foodcat.gateway._NEXT_SHAP_START", None),
            patch("foodcat.gateway.monotonic", side_effect=[100, 101.1, 190]),
            patch("foodcat.shap_explanation.explain_shap", return_value=demo_result()) as explain,
        ):
            client = create_app().test_client()
            other = create_app().test_client()
            self.assertEqual(client.post(SHAP_ROUTE, json={}).status_code, 400)
            self.assertEqual(client.post(SHAP_ROUTE, json=DEMO_DELIVERY).status_code, 200)
            limited = other.post(SHAP_ROUTE, json=DEMO_DELIVERY)
            self.assertEqual(limited.status_code, 429)
            self.assertEqual(limited.headers["Retry-After"], "89")
            self.assertEqual(other.get("/health").status_code, 200)
            self.assertEqual(other.post("/api/predict", json=DEMO_DELIVERY).status_code, 200)
            self.assertEqual(other.post(SHAP_ROUTE, json=DEMO_DELIVERY).status_code, 200)
        self.assertEqual(explain.call_count, 2)

    def test_oversized_json_is_rejected_before_inference(self):
        oversized = {**DEMO_DELIVERY, "padding": "x" * (16 * 1024)}
        with patch("foodcat.shap_explanation.explain_shap") as explain:
            response = self.client.post(SHAP_ROUTE, json=oversized)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.get_json(), {"error": "Request Entity Too Large"})
        explain.assert_not_called()

    def test_concurrent_shap_is_busy_but_prediction_and_lime_can_continue(self):
        started, release = Event(), Event()
        expected = demo_result()

        def hold_shap_slot(_features):
            started.set()
            if not release.wait(timeout=15):
                raise TimeoutError("Test did not release the SHAP slot")
            return expected

        def send_first_request():
            return self.app.test_client().post(SHAP_ROUTE, json=DEMO_DELIVERY)

        with patch("foodcat.shap_explanation.explain_shap", side_effect=hold_shap_slot) as explain:
            with ThreadPoolExecutor(max_workers=1) as executor:
                first = executor.submit(send_first_request)
                try:
                    self.assertTrue(started.wait(timeout=5))
                    other = create_app().test_client()
                    busy = other.post(SHAP_ROUTE, json=DEMO_DELIVERY)
                    self.assertEqual(busy.status_code, 503)
                    self.assertIn("in progress", busy.get_json()["error"])
                    self.assertEqual(other.post(SHAP_ROUTE, json={}).status_code, 400)
                    explain.assert_called_once()
                    prediction = other.post("/api/predict", json=DEMO_DELIVERY)
                    lime = other.post("/api/explain/lime", json=DEMO_DELIVERY)
                    self.assertEqual((prediction.status_code, lime.status_code), (200, 200))
                    self.assertEqual(prediction.get_json()["predicted_delivery_time_minutes"],
                                     lime.get_json()["black_box_prediction_minutes"])
                    self.assertFalse(first.done())
                finally:
                    release.set()
                self.assert_serialized(first.result(timeout=5), expected)
