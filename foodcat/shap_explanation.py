"""The notebook's exact Shapley enumeration over the original delivery features."""

import warnings
from collections.abc import Mapping

import joblib
import numpy as np
import pandas as pd

from . import inference

_ARTIFACTS = joblib.load(inference._ARTIFACT_DIR / "shap_artifacts.joblib")
_BACKGROUND = _ARTIFACTS["Background Data"]
_WEIGHTS = _ARTIFACTS["Shapley Weights"]
_BATCH_SIZE = _ARTIFACTS["Batch Size"]
_FEATURES = list(inference._FEATURES)


def calculate_coalition_values(
    instance: pd.DataFrame, background: pd.DataFrame, batch_size: int = _BATCH_SIZE
) -> np.ndarray:
    """Return the mean pipeline prediction for each coalition in bitmask order."""
    p = len(_FEATURES)
    number_of_coalitions = 2 ** p
    coalition_values = np.zeros(number_of_coalitions)
    n_background = len(background)

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="X does not have valid feature names, but LGBMRegressor was fitted with feature names",
            category=UserWarning,
        )
        for start in range(0, number_of_coalitions, batch_size):
            end = min(start + batch_size, number_of_coalitions)
            coalition_ids = np.arange(start, end)
            present = (coalition_ids[:, None] & (1 << np.arange(p))) != 0

            batch_data = {}
            for j, feature in enumerate(_FEATURES):
                batch_data[feature] = np.where(
                    np.repeat(present[:, j], n_background),
                    instance[feature].iloc[0],
                    np.tile(background[feature].to_numpy(), len(coalition_ids)),
                )
            batch_df = pd.DataFrame(batch_data)[_FEATURES]
            predictions = inference._PIPELINE.predict(batch_df)
            coalition_values[start:end] = predictions.reshape(len(coalition_ids), n_background).mean(axis=1)
            del batch_data, batch_df, predictions

    return coalition_values


def calculate_shap_values(coalition_values: np.ndarray) -> np.ndarray:
    """Accumulate factorial-weighted marginal contributions in notebook order."""
    p = len(_FEATURES)
    shap_values = np.zeros(p)

    for j in range(p):
        for coalition_id in range(2 ** p):
            if coalition_id & (1 << j):
                continue

            coalition_size = coalition_id.bit_count()
            extended_coalition = coalition_id | (1 << j)
            marginal_contribution = coalition_values[extended_coalition] - coalition_values[coalition_id]
            weight = _WEIGHTS[coalition_size]
            shap_values[j] += weight * marginal_contribution

    return shap_values


def explain_shap(instance: Mapping[str, object]) -> dict:
    """Explain one validated delivery using the notebook's fixed background."""
    features = inference.validate_input(instance)
    row = pd.DataFrame([features], columns=_FEATURES)
    values = calculate_coalition_values(row, _BACKGROUND)
    contributions = calculate_shap_values(values)

    baseline = values[0]
    prediction = values[-1]
    reconstructed = baseline + contributions.sum()
    reconstruction_error = abs(prediction - reconstructed)
    return {
        "Black-box Prediction": prediction,
        "Baseline": baseline,
        "Reconstructed Prediction": reconstructed,
        "Reconstruction Error": reconstruction_error,
        "SHAP Values": pd.Series(contributions, index=_FEATURES),
    }
