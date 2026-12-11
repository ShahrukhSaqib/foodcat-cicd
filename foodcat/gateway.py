"""Serve the Food Cat frontend, delivery predictions, explanations, health and build information."""

import math
import os
from pathlib import Path
from threading import Lock
from time import monotonic

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import BadRequest, HTTPException

from .version import build_info

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
_SHAP_LOCK = Lock()
_NEXT_SHAP_START = None


def _read_delivery_features():
    object_required = "Send the delivery features as a JSON object."
    if not request.is_json:
        raise BadRequest(object_required)
    try:
        features = request.get_json()
    except BadRequest as error:
        raise BadRequest("The request body is empty or contains malformed JSON.") from error
    if not isinstance(features, dict):
        raise BadRequest(object_required)
    return features


def create_app():
    app = Flask("gateway", static_folder=str(WEB_DIR), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    shap_interval = int(os.environ.get("FOODCAT_SHAP_INTERVAL_SECONDS", "0"))
    instance = os.environ.get("INSTANCE_NAME", "gateway")
    running = build_info()

    @app.after_request
    def safe_headers(response):
        response.headers["X-Instance"] = instance
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return response

    @app.errorhandler(HTTPException)
    def http_problem(error):
        return jsonify(error=error.name), error.code

    @app.get("/")
    def home():
        return send_from_directory(WEB_DIR, "index.html")

    @app.get("/health")
    def health():
        return jsonify(service="gateway", instance=instance, status="ok")

    @app.get("/api/version")
    def version():
        return jsonify(running)

    @app.post("/api/predict")
    def predict():
        try:
            features = _read_delivery_features()
        except BadRequest as error:
            return jsonify(error=error.description), 400

        # Load the model on the first prediction request so the other routes can start independently.
        from .inference import InputValidationError, predict_delivery_time

        try:
            minutes = predict_delivery_time(features)
        except InputValidationError as error:
            return jsonify(error=str(error)), 400
        return jsonify(predicted_delivery_time_minutes=minutes, model="LightGBM")

    @app.post("/api/explain/lime")
    def explain_delivery():
        try:
            features = _read_delivery_features()
        except BadRequest as error:
            return jsonify(error=error.description), 400

        from .inference import InputValidationError
        from .lime_explanation import explain_lime

        try:
            result = explain_lime(features)
        except InputValidationError as error:
            return jsonify(error=str(error)), 400

        black_box = float(result["Black-box Prediction"])
        surrogate = float(result["Surrogate Prediction"])
        fidelity = float(result["Fidelity"])
        coefficients = [
            {"feature": str(feature), "coefficient": float(value)}
            for feature, value in result["Coefficients"].items()
        ]
        if not (
            math.isfinite(black_box)
            and math.isfinite(surrogate)
            and not math.isinf(fidelity)
            and all(math.isfinite(entry["coefficient"]) for entry in coefficients)
        ):
            raise RuntimeError("LIME produced a non-finite prediction, coefficient or infinite fidelity.")

        return jsonify(
            black_box_prediction_minutes=black_box,
            surrogate_prediction_minutes=surrogate,
            fidelity=None if math.isnan(fidelity) else fidelity,
            coefficients=coefficients,
        )

    @app.post("/api/explain/shap")
    def explain_delivery_shap():
        global _NEXT_SHAP_START
        try:
            features = _read_delivery_features()
        except BadRequest as error:
            return jsonify(error=error.description), 400

        from .inference import InputValidationError, validate_input

        # Check input before reserving the process-wide calculation slot.
        try:
            validated = validate_input(features)
        except InputValidationError as error:
            return jsonify(error=str(error)), 400

        if not _SHAP_LOCK.acquire(blocking=False):
            return jsonify(error="Another SHAP explanation is in progress. Please try again shortly."), 503

        try:
            if shap_interval > 0:
                now = monotonic()
                retry_after = math.ceil(_NEXT_SHAP_START - now) if _NEXT_SHAP_START is not None else 0
                if retry_after > 0:
                    response = jsonify(error=f"SHAP is rate limited. Please try again in {retry_after} seconds.")
                    response.headers["Retry-After"] = str(retry_after)
                    return response, 429
                _NEXT_SHAP_START = now + shap_interval
            from .shap_explanation import explain_shap

            result = explain_shap(validated)
        finally:
            _SHAP_LOCK.release()

        metrics = {
            "black_box_prediction_minutes": float(result["Black-box Prediction"]),
            "baseline_minutes": float(result["Baseline"]),
            "reconstructed_prediction_minutes": float(result["Reconstructed Prediction"]),
            "reconstruction_error_minutes": float(result["Reconstruction Error"]),
        }
        shap_values = [
            {"feature": str(feature), "value": float(value)}
            for feature, value in result["SHAP Values"].items()
        ]
        if not all(math.isfinite(value) for value in metrics.values()) or not all(
            math.isfinite(entry["value"]) for entry in shap_values
        ):
            raise RuntimeError("SHAP produced a non-finite explanation.")

        return jsonify(**metrics, shap_values=shap_values)

    @app.post("/api/explain/compare")
    def compare_delivery_explanations():
        try:
            payload = _read_delivery_features()
        except BadRequest as error:
            return jsonify(error=error.description), 400

        from .explanation_comparison import compare_supplied_explanations
        from .inference import InputValidationError

        try:
            result = compare_supplied_explanations(payload)
        except InputValidationError as error:
            return jsonify(error=str(error)), 400

        directional = result["Directional Agreement"]
        return jsonify(
            source="client_supplied",
            lime_top_three=result["LIME Top 3"],
            shap_top_three=result["SHAP Top 3"],
            shared_features=result["Shared Features"],
            feature_agreement=result["Feature Agreement"],
            comparable_features=result["Comparable Features"],
            directional_agreement=None if math.isnan(directional) else float(directional),
        )

    return app


def main(host=None, port=None):
    if host is None:
        host = os.environ.get("HOST", DEFAULT_HOST)
    if port is None:
        port = int(os.environ.get("PORT", DEFAULT_PORT))
    create_app().run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
