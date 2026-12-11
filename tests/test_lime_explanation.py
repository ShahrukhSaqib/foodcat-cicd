"""Regression tests for the notebook's weighted LIME surrogate."""

import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np
import pandas as pd

from foodcat import inference
from foodcat.lime_explanation import explain_lime, generate_perturbations, lime_representation

PRIVATE_REFERENCE = Path(__file__).resolve().parent.parent / "data" / "foodcat-held-out-verification.json"

# Fictional inputs for tests that run independently of the private exports.
DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}


class LimeExplanationTests(TestCase):
    def test_perturbations_include_the_original_and_keep_model_feature_order(self):
        row = pd.DataFrame([DEMO_DELIVERY])
        samples = generate_perturbations(row)
        self.assertEqual(samples.shape, (5000, 16))
        self.assertEqual(tuple(samples.columns), inference._FEATURES)
        self.assertEqual(samples.iloc[0].to_dict(), DEMO_DELIVERY)
        representation = lime_representation(samples, row)
        self.assertEqual(tuple(representation.columns), inference._FEATURES)
        categories = inference._FEATURE_METADATA["Categorical Features"]
        self.assertTrue((representation.loc[0, categories] == 1).all())

    def test_seed_42_is_repeatable_and_reuses_loaded_artifacts_and_pipeline(self):
        with patch("joblib.load", side_effect=AssertionError("An artifact was loaded again")):
            with patch.object(inference._PIPELINE, "predict", wraps=inference._PIPELINE.predict) as predict:
                first = explain_lime(DEMO_DELIVERY)
                second = explain_lime(DEMO_DELIVERY, seed=42)
        self.assertEqual(predict.call_count, 2)
        for call in predict.call_args_list:
            self.assertEqual(call.args[0].shape, (5000, 16))
        for key in ("Black-box Prediction", "Surrogate Prediction", "Fidelity"):
            self.assertEqual(first[key], second[key])
        pd.testing.assert_series_equal(first["Coefficients"], second["Coefficients"], check_exact=True)

    def test_invalid_inputs_fail_before_sampling(self):
        missing = {name: value for name, value in DEMO_DELIVERY.items() if name != "City"}
        cases = [
            (missing, "Missing required features: City"),
            ({**DEMO_DELIVERY, "Weather_conditions": "Snow"}, "Weather_conditions must be one of"),
            ({**DEMO_DELIVERY, "Order_hour": "17"}, "Order_hour must be a real number"),
            ({**DEMO_DELIVERY, "distance_km": np.nan}, "distance_km must be finite"),
            ({**DEMO_DELIVERY, "Pickup_delay": 16}, "Pickup_delay must be between"),
        ]
        with patch("foodcat.lime_explanation.generate_perturbations") as perturb:
            for instance, message in cases:
                with self.subTest(message=message), self.assertRaisesRegex(inference.InputValidationError, message):
                    explain_lime(instance)
            perturb.assert_not_called()

    @skipUnless(PRIVATE_REFERENCE.is_file(), "Local held-out verification export is unavailable")
    def test_matches_all_five_notebook_explanations(self):
        observations = json.loads(PRIVATE_REFERENCE.read_text(encoding="utf-8"))["observations"]
        self.assertEqual(len(observations), 5)
        for row in observations:
            with self.subTest(observation=row["observation"]):
                actual = explain_lime(row["features"])
                for result_key, recorded_key in (
                    ("Black-box Prediction", "Black-box Prediction"),
                    ("Surrogate Prediction", "LIME Surrogate Prediction"),
                    ("Fidelity", "LIME Fidelity"),
                ):
                    self.assertAlmostEqual(actual[result_key], float(row["recorded"][recorded_key]), delta=1e-12)

                expected = row["feature_explanations"]
                coefficients = actual["Coefficients"]
                self.assertEqual(list(coefficients.index), list(expected))
                expected_values = [float(values["LIME Coefficient"]) for values in expected.values()]
                np.testing.assert_allclose(coefficients, expected_values, rtol=0, atol=1e-12)
                np.testing.assert_array_equal(np.sign(coefficients.to_numpy()), np.sign(expected_values))
