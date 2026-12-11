"""Validate delivery features and predict minutes with the trained pipeline."""

import math
from collections.abc import Mapping
from numbers import Real
from pathlib import Path

import joblib
import pandas as pd

_ARTIFACT_DIR = Path(__file__).resolve().parent.parent / "ml_artifacts"
_PIPELINE = joblib.load(_ARTIFACT_DIR / "final_model.joblib")
_FEATURE_METADATA = joblib.load(_ARTIFACT_DIR / "feature_information.joblib")
_FEATURES = tuple(_PIPELINE.feature_names_in_)

if _FEATURES != tuple(_FEATURE_METADATA["Selected Features"]):
    raise RuntimeError("The saved feature metadata does not match the pipeline's input columns.")


class InputValidationError(ValueError):
    """Invalid delivery features with an error message suitable for the caller."""


def validate_input(features: Mapping[str, object]) -> dict[str, float | str]:
    """Return the required features with validated values, or raise ValueError."""
    if not isinstance(features, Mapping):
        raise InputValidationError("Delivery features must be provided as a mapping of feature names to values.")

    missing = [name for name in _FEATURES if name not in features]
    if missing:
        raise InputValidationError("Missing required features: " + ", ".join(missing))

    validated = {}
    for name, bounds in _FEATURE_METADATA["Numerical Ranges"].items():
        value = features[name]
        if isinstance(value, bool) or not isinstance(value, Real):
            raise InputValidationError(f"{name} must be a real number.")
        if not -math.inf < value < math.inf:
            raise InputValidationError(f"{name} must be finite.")

        minimum, maximum = bounds["Minimum"], bounds["Maximum"]
        if not minimum <= value <= maximum:
            raise InputValidationError(f"{name} must be between {minimum} and {maximum} inclusive.")
        validated[name] = float(value)

    for name, allowed in _FEATURE_METADATA["Categorical Values"].items():
        value = features[name]
        if not isinstance(value, str) or value not in allowed:
            raise InputValidationError(f"{name} must be one of: {', '.join(allowed)}.")
        validated[name] = value

    return validated


def predict_delivery_time(features: Mapping[str, object]) -> float:
    """Return the predicted delivery time in minutes for one observation."""
    validated = validate_input(features)
    row = pd.DataFrame([validated], columns=_FEATURES)
    return float(_PIPELINE.predict(row)[0])
