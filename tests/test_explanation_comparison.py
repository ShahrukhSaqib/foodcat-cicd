"""Compare the saved notebook results without running either explainer."""

import json
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

import pandas as pd

from foodcat.explanation_comparison import compare_explanations
from foodcat.gateway import create_app
from foodcat.inference import _FEATURES

PRIVATE_REFERENCE = Path(__file__).resolve().parent.parent / "data" / "foodcat-held-out-verification.json"
ROUTE = "/api/explain/compare"
DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}


def payload(features, lime, shap):
    return {
        "lime": {
            "features": dict(features),
            "coefficients": [{"feature": name, "coefficient": value} for name, value in lime.items()],
        },
        "shap": {
            "features": dict(features),
            "shap_values": [{"feature": name, "value": value} for name, value in shap.items()],
        },
    }


class ComparisonTests(TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    @skipUnless(PRIVATE_REFERENCE.is_file(), "Local held-out verification export is unavailable")
    def test_all_five_notebook_comparisons_without_inference(self):
        rows = json.loads(PRIVATE_REFERENCE.read_text(encoding="utf-8"))["observations"]
        self.assertEqual(len(rows), 5)
        list_fields = {
            "lime_top_three": "LIME Top 3", "shap_top_three": "SHAP Top 3",
            "shared_features": "Shared Features", "comparable_features": "Comparable Features",
        }
        with (
            patch("foodcat.inference._PIPELINE.predict", side_effect=AssertionError("Unexpected inference")),
            patch("foodcat.lime_explanation.explain_lime", side_effect=AssertionError("Unexpected LIME")),
            patch("foodcat.shap_explanation.explain_shap", side_effect=AssertionError("Unexpected SHAP")),
        ):
            for row in rows:
                with self.subTest(observation=row["observation"]):
                    entries = row["feature_explanations"]
                    request_body = payload(
                        row["features"],
                        {name: float(scores["LIME Coefficient"]) for name, scores in entries.items()},
                        {name: float(scores["SHAP Value"]) for name, scores in entries.items()},
                    )
                    response = self.client.post(ROUTE, json=request_body)
                    self.assertEqual(response.status_code, 200)
                    recorded = row["recorded"]
                    expected = {
                        key: recorded[field].split(", ") if recorded[field] else []
                        for key, field in list_fields.items()
                    }
                    directional = recorded["Directional Agreement"]
                    expected.update(
                        source="client_supplied",
                        feature_agreement=float(recorded["Feature Agreement"]),
                        directional_agreement=float(directional) if directional else None,
                    )
                    self.assertEqual(response.get_json(), expected)

    def test_rejects_invalid_bodies_and_mismatched_snapshots(self):
        zeros = dict.fromkeys(_FEATURES, 0)
        mismatched = payload(DEMO_DELIVERY, zeros, zeros)
        mismatched["shap"]["features"]["Order_hour"] = 18
        response = self.client.post(ROUTE, json=mismatched)
        self.assertEqual(response.status_code, 400)
        self.assertIn("same delivery features", response.get_json()["error"])

        missing = payload(DEMO_DELIVERY, zeros, zeros)
        del missing["lime"]["features"]["City"]
        response = self.client.post(ROUTE, json=missing)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Missing required features: City", response.get_json()["error"])
        self.assertEqual(self.client.post(ROUTE, json=[]).status_code, 400)
        self.assertEqual(self.client.post(ROUTE, data="{", content_type="application/json").status_code, 400)

    def test_rejects_incomplete_duplicate_unknown_and_non_finite_values(self):
        zeros = dict.fromkeys(_FEATURES, 0)
        for invalid in ([], {"feature": "unknown", "value": 0},
                        {"feature": _FEATURES[1], "value": 0},
                        {"feature": _FEATURES[0], "value": float("inf")},
                        {"feature": _FEATURES[0], "value": True},
                        {"feature": _FEATURES[0], "value": "1"}):
            with self.subTest(invalid=invalid):
                request_body = payload(DEMO_DELIVERY, zeros, zeros)
                if isinstance(invalid, list):
                    request_body["shap"]["shap_values"] = invalid
                else:
                    request_body["shap"]["shap_values"][0] = invalid
                self.assertEqual(self.client.post(ROUTE, json=request_body).status_code, 400)

    def test_value_order_cannot_change_notebook_tie_breaking(self):
        zeros = dict.fromkeys(reversed(_FEATURES), 0)
        response = self.client.post(ROUTE, json=payload(DEMO_DELIVERY, zeros, zeros))
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["lime_top_three"], list(_FEATURES[:3]))
        self.assertEqual(result["shap_top_three"], list(_FEATURES[:3]))
        self.assertEqual(result["feature_agreement"], 1)
        self.assertIsNone(result["directional_agreement"])

    def test_background_contrast_and_near_zero_rules(self):
        instance = pd.DataFrame([{"Festival": "No", "City": "Urban", "Weather_conditions": "Sunny"}])
        background = pd.DataFrame({
            "Festival": ["No", "No"], "City": ["Metropolitian", "Metropolitian"],
            "Weather_conditions": ["Sunny", "Fog"],
        })
        lime = pd.Series({"Festival": 3, "City": 2, "Weather_conditions": 1})
        shap = pd.Series({"Festival": -3, "City": 2, "Weather_conditions": -1.0})
        result = compare_explanations(lime, shap, instance, background)
        self.assertEqual(result["Comparable Features"], ["Weather_conditions"])
        self.assertEqual(result["Directional Agreement"], 0)

        shap["Weather_conditions"] = 1e-10
        result = compare_explanations(lime, shap, instance, background)
        self.assertEqual(result["Comparable Features"], [])
        self.assertNotEqual(result["Directional Agreement"], result["Directional Agreement"])
