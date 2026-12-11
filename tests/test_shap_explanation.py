"""Tests for exact Shapley enumeration and the notebook's held-out results."""

import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np
import pandas as pd

from foodcat import inference
from foodcat.shap_explanation import calculate_shap_values, explain_shap

PRIVATE_REFERENCE = Path(__file__).resolve().parent.parent / "data" / "foodcat-held-out-verification.json"

DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}


class ShapExplanationTests(TestCase):
    def test_factorial_weights_split_an_interaction_between_its_features(self):
        coalitions = np.arange(2 ** 16)
        first = (coalitions & 1) != 0
        second = (coalitions & 2) != 0
        values = 20 + 5 * first - 3 * second + 4 * (first & second)
        expected = np.array([7, -1] + [0] * 14)
        np.testing.assert_allclose(calculate_shap_values(values), expected, rtol=0, atol=1e-10)

    def test_full_batches_repeatability_reconstruction_and_artifact_reuse(self):
        pipeline_predict = inference._PIPELINE.predict
        batch_sizes = []

        def observe_batch(batch):
            batch_sizes.append(len(batch))
            self.assertEqual(tuple(batch.columns), inference._FEATURES)
            return pipeline_predict(batch)

        with patch("joblib.load", side_effect=AssertionError("An artifact was loaded again")):
            # Record only counts so the test does not retain the prediction batches.
            with patch.object(inference._PIPELINE, "predict", new=observe_batch):
                first = explain_shap(DEMO_DELIVERY)
                second = explain_shap(dict(reversed(list(DEMO_DELIVERY.items()))))

        self.assertEqual(batch_sizes, [1024 * 50] * (2 * 64))
        for key in ("Black-box Prediction", "Baseline", "Reconstructed Prediction", "Reconstruction Error"):
            self.assertEqual(first[key], second[key])
        self.assertAlmostEqual(first["Black-box Prediction"], 29.742743924323154, delta=1e-10)
        self.assertAlmostEqual(first["Baseline"], 26.821156372839162, delta=1e-10)
        self.assertLess(first["Reconstruction Error"], 1e-10)
        self.assertEqual(tuple(first["SHAP Values"].index), inference._FEATURES)
        pd.testing.assert_series_equal(first["SHAP Values"], second["SHAP Values"], check_exact=True)

    def test_invalid_inputs_fail_before_calculating_coalitions(self):
        missing = {name: value for name, value in DEMO_DELIVERY.items() if name != "City"}
        cases = [
            (missing, "Missing required features: City"),
            ({**DEMO_DELIVERY, "Weather_conditions": "Snow"}, "Weather_conditions must be one of"),
            ({**DEMO_DELIVERY, "Order_hour": "17"}, "Order_hour must be a real number"),
            ({**DEMO_DELIVERY, "distance_km": np.inf}, "distance_km must be finite"),
            ({**DEMO_DELIVERY, "Pickup_delay": 16}, "Pickup_delay must be between"),
        ]
        with patch("foodcat.shap_explanation.calculate_coalition_values") as calculate:
            for instance, message in cases:
                with self.subTest(message=message), self.assertRaisesRegex(inference.InputValidationError, message):
                    explain_shap(instance)
            calculate.assert_not_called()

    @skipUnless(PRIVATE_REFERENCE.is_file(), "Local held-out verification export is unavailable")
    def test_matches_all_five_notebook_explanations(self):
        observations = json.loads(PRIVATE_REFERENCE.read_text(encoding="utf-8"))["observations"]
        self.assertEqual(len(observations), 5)
        for row in observations:
            with self.subTest(observation=row["observation"]):
                actual = explain_shap(row["features"])
                for key, original in (
                    ("Black-box Prediction", "Black-box Prediction"),
                    ("Baseline", "SHAP Baseline"),
                    ("Reconstructed Prediction", "SHAP Reconstructed Prediction"),
                    ("Reconstruction Error", "SHAP Reconstruction Error"),
                ):
                    self.assertAlmostEqual(actual[key], float(row["recorded"][original]), delta=1e-10)
                self.assertLess(actual["Reconstruction Error"], 1e-10)
                expected = row["feature_explanations"]
                values = actual["SHAP Values"]
                self.assertEqual(list(values.index), list(expected))
                reference = [float(entry["SHAP Value"]) for entry in expected.values()]
                np.testing.assert_allclose(values, reference, rtol=0, atol=1e-10)
                np.testing.assert_array_equal(np.sign(values.to_numpy()), np.sign(reference))
