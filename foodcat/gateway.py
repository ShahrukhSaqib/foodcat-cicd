"""Serve the Food Cat frontend, delivery predictions, health and build information."""

import os
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import BadRequest, HTTPException

from .version import build_info

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def create_app():
    app = Flask("gateway", static_folder=str(WEB_DIR), static_url_path="/static")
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
        if not request.is_json:
            return jsonify(error="Send the delivery features as a JSON object."), 400
        try:
            features = request.get_json()
        except BadRequest:
            return jsonify(error="The request body is empty or contains malformed JSON."), 400
        if not isinstance(features, dict):
            return jsonify(error="Send the delivery features as a JSON object."), 400

        # Load the model on the first prediction request so the other routes can start independently.
        from .inference import InputValidationError, predict_delivery_time

        try:
            minutes = predict_delivery_time(features)
        except InputValidationError as error:
            return jsonify(error=str(error)), 400
        return jsonify(predicted_delivery_time_minutes=minutes, model="LightGBM")

    return app


def main(host=None, port=None):
    if host is None:
        host = os.environ.get("HOST", DEFAULT_HOST)
    if port is None:
        port = int(os.environ.get("PORT", DEFAULT_PORT))
    create_app().run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
