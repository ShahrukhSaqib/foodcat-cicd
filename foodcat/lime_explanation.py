"""The notebook's custom LIME method, using the saved training statistics."""

import warnings
from collections.abc import Mapping

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from . import inference

_ARTIFACTS = joblib.load(inference._ARTIFACT_DIR / "lime_artifacts.joblib")
_TRAINING_FEATURES = _ARTIFACTS["Training Features"]
_MEANS = _ARTIFACTS["Numerical Means"]
_STDS = _ARTIFACTS["Numerical Standard Deviations"]
_NUM_SAMPLES = _ARTIFACTS["Number of Samples"]
_KERNEL_WIDTH = _ARTIFACTS["Kernel Width"]
_SEED = _ARTIFACTS["Random Seed"]

_FEATURES = list(inference._FEATURES)
_NUMERICAL = inference._FEATURE_METADATA["Numerical Features"]
_CATEGORICAL = inference._FEATURE_METADATA["Categorical Features"]


def generate_perturbations(instance: pd.DataFrame, num_samples: int = _NUM_SAMPLES, seed: int = _SEED) -> pd.DataFrame:
    """Sample each feature independently with replacement and replace row zero with the input."""
    rng = np.random.default_rng(seed)
    perturbed = pd.DataFrame()
    for feature in _FEATURES:
        perturbed[feature] = rng.choice(
            _TRAINING_FEATURES[feature].to_numpy(), size=num_samples, replace=True
        )
    perturbed.iloc[0] = instance.iloc[0]
    return perturbed


def lime_representation(data: pd.DataFrame, instance: pd.DataFrame) -> pd.DataFrame:
    """Standardize numerical features and mark categorical matches to the input."""
    representation = pd.DataFrame(index=data.index)
    for feature in _NUMERICAL:
        representation[feature] = (data[feature] - _MEANS[feature]) / _STDS[feature]
    for feature in _CATEGORICAL:
        representation[feature] = (data[feature] == instance[feature].iloc[0]).astype(int)
    return representation[_FEATURES]


def explain_lime(instance: Mapping[str, object], seed: int = _SEED, num_samples: int = _NUM_SAMPLES) -> dict:
    """Return a local weighted linear explanation for one validated delivery."""
    features = inference.validate_input(instance)
    row = pd.DataFrame([features], columns=_FEATURES)
    samples = generate_perturbations(row, num_samples=num_samples, seed=seed)

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="X does not have valid feature names, but LGBMRegressor was fitted with feature names",
            category=UserWarning,
        )
        predictions = inference._PIPELINE.predict(samples)

    representation = lime_representation(samples, row)
    original = lime_representation(row, row)
    distances = np.sqrt(
        np.sum((representation.to_numpy() - original.to_numpy()) ** 2, axis=1)
    )
    weights = np.exp(-(distances ** 2) / (2 * _KERNEL_WIDTH ** 2))

    surrogate = LinearRegression()
    surrogate.fit(representation, predictions, sample_weight=weights)
    surrogate_predictions = surrogate.predict(representation)

    weighted_mean = np.sum(weights * predictions) / np.sum(weights)
    weighted_sse = np.sum(weights * (predictions - surrogate_predictions) ** 2)
    weighted_sst = np.sum(weights * (predictions - weighted_mean) ** 2)
    fidelity = 1 - weighted_sse / weighted_sst if weighted_sst > 0 else np.nan

    coefficients = pd.Series(surrogate.coef_, index=_FEATURES)
    return {
        "Black-box Prediction": predictions[0],
        "Surrogate Prediction": surrogate.predict(original)[0],
        "Fidelity": fidelity,
        "Coefficients": coefficients,
    }
