"""Regression checks for the exported delivery-time model and its input schema."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import joblib

from foodcat.inference import predict_delivery_time, validate_input

ARTIFACT_DIR = Path(__file__).resolve().parent.parent / "ml_artifacts"


class InferenceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        training = joblib.load(ARTIFACT_DIR / "lime_artifacts.joblib")["Training Features"]
        cls.first_observation = training.iloc[0]

    def setUp(self):
        self.features = self.first_observation.to_dict()

    def test_saved_observation_predicts_expected_minutes_in_any_input_order(self):
        self.assertEqual(self.first_observation.name, 25130)
        reversed_features = dict(reversed(list(self.features.items())))

        with patch("foodcat.inference.joblib.load", side_effect=AssertionError("Artifacts reloaded")):
            self.assertAlmostEqual(predict_delivery_time(self.features), 29.043091, places=6)
            self.assertAlmostEqual(predict_delivery_time(reversed_features), 29.043091, places=6)

    def test_reports_all_missing_features(self):
        del self.features["Delivery_person_Age"]
        del self.features["City"]
        with self.assertRaisesRegex(ValueError, "Missing required features: Delivery_person_Age, City"):
            predict_delivery_time(self.features)

    def test_rejects_invalid_categories(self):
        for value in ("snow", "windy", None, 1):
            with self.subTest(value=value):
                self.features["Weather_conditions"] = value
                with self.assertRaisesRegex(ValueError, "Weather_conditions must be one of"):
                    validate_input(self.features)

    def test_rejects_invalid_numerical_types(self):
        for value in ("4.6", True, None, 4.6 + 0j):
            with self.subTest(value=value):
                self.features["Delivery_person_Ratings"] = value
                with self.assertRaisesRegex(ValueError, "Delivery_person_Ratings must be a real number"):
                    validate_input(self.features)

    def test_rejects_non_finite_numbers(self):
        for value in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(value=value):
                self.features["Delivery_person_Ratings"] = value
                with self.assertRaisesRegex(ValueError, "Delivery_person_Ratings must be finite"):
                    validate_input(self.features)

    def test_enforces_inclusive_training_ranges(self):
        for value in (19, 40):
            with self.subTest(value=value):
                self.features["Delivery_person_Age"] = value
                with self.assertRaisesRegex(ValueError, "Delivery_person_Age must be between"):
                    validate_input(self.features)

        for value in (20, 39):
            with self.subTest(value=value):
                self.features["Delivery_person_Age"] = value
                self.assertEqual(validate_input(self.features)["Delivery_person_Age"], value)
