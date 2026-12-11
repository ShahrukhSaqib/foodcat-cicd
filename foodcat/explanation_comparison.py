"""Compare supplied explanations using the notebook's top-three rules."""

import math

import numpy as np
import pandas as pd

from . import inference
from .shap_explanation import _BACKGROUND

_CATEGORICAL = inference._FEATURE_METADATA["Categorical Features"]


def compare_explanations(lime_coefficients, shap_contributions, instance, background):
    """Return the notebook's feature and directional agreement results."""
    lime_top3 = lime_coefficients.abs().nlargest(3).index.tolist()
    shap_top3 = shap_contributions.abs().nlargest(3).index.tolist()
    shared_features = [feature for feature in lime_top3 if feature in shap_top3]
    feature_agreement = len(shared_features) / 3

    directional_matches = []
    comparable_features = []
    for feature in shared_features:
        if feature not in _CATEGORICAL:
            continue
        matches = background[feature] == instance[feature].iloc[0]
        if matches.all() or not matches.any():
            continue

        lime_value = lime_coefficients[feature]
        shap_value = shap_contributions[feature]
        if np.isclose(lime_value, 0, atol=1e-10) or np.isclose(shap_value, 0, atol=1e-10):
            continue
        comparable_features.append(feature)
        directional_matches.append(np.sign(lime_value) == np.sign(shap_value))

    return {
        "LIME Top 3": lime_top3,
        "SHAP Top 3": shap_top3,
        "Shared Features": shared_features,
        "Feature Agreement": feature_agreement,
        "Comparable Features": comparable_features,
        "Directional Agreement": np.mean(directional_matches) if directional_matches else np.nan,
    }


def _read_values(explanation, method, list_key, value_key):
    entries = explanation.get(list_key)
    features = inference._FEATURES
    if not isinstance(entries, list) or len(entries) != len(features):
        raise inference.InputValidationError(f"{method} {list_key} must contain all 16 model features.")

    values = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"feature", value_key}:
            raise inference.InputValidationError(f"Each {method} entry must contain feature and {value_key}.")
        feature = entry["feature"]
        if not isinstance(feature, str) or feature not in features or feature in values:
            raise inference.InputValidationError(f"{method} must contain each model feature exactly once.")
        value = entry[value_key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise inference.InputValidationError(f"{method} {value_key} for {feature} must be a finite number.")
        try:
            value = float(value)
        except OverflowError:
            value = math.inf
        if not math.isfinite(value):
            raise inference.InputValidationError(f"{method} {value_key} for {feature} must be a finite number.")
        values[feature] = value

    # Restore notebook feature order so equal magnitudes have the original tie order.
    return pd.Series(values, index=list(features), dtype=float)


def compare_supplied_explanations(payload):
    """Validate both declared snapshots and compare their supplied values without model inference."""
    lime = payload.get("lime")
    shap = payload.get("shap")
    if not isinstance(lime, dict) or not isinstance(shap, dict):
        raise inference.InputValidationError("Send both LIME and SHAP results with their delivery features.")

    lime_features = inference.validate_input(lime.get("features"))
    shap_features = inference.validate_input(shap.get("features"))
    if lime_features != shap_features:
        raise inference.InputValidationError("LIME and SHAP must use the same delivery features.")

    coefficients = _read_values(lime, "LIME", "coefficients", "coefficient")
    contributions = _read_values(shap, "SHAP", "shap_values", "value")
    instance = pd.DataFrame([lime_features], columns=inference._FEATURES)
    return compare_explanations(coefficients, contributions, instance, _BACKGROUND)
