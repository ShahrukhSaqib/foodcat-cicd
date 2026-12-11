"""Check an extracted FoodCat release locally or verify a deployed gateway."""

import argparse
from contextlib import contextmanager
from importlib import import_module
import json
import math
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent
TITLE = b"<title>FoodCat Delivery Operations Dashboard</title>"
DEMO_DELIVERY = {
    "Delivery_person_Age": 31, "Delivery_person_Ratings": 4.7, "Restaurant_latitude": 12.935,
    "Restaurant_longitude": 77.615, "Weather_conditions": "Sunny", "Road_traffic_density": "Medium",
    "Vehicle_condition": 0, "Type_of_order": "Buffet", "Type_of_vehicle": "motorcycle",
    "multiple_deliveries": 1, "Festival": "No", "City": "Metropolitian", "distance_km": 11,
    "Order_hour": 17, "Pickup_delay": 10, "Day_of_week": "Wednesday",
}
EXPECTED_MINUTES = 29.742743924323154
PRIVATE_PATHS = (
    "/ml_artifacts/final_model.joblib",
    "/static/ml_artifacts/final_model.joblib",
    "/static/ml_artifacts/feature_information.joblib",
    "/static/ml_artifacts/lime_artifacts.joblib",
    "/static/ml_artifacts/shap_artifacts.joblib",
    "/static/reference/foodcat-explainable-delivery-time-prediction.ipynb",
    "/static/data/foodcat-held-out-verification.json",
    "/static/.env",
)


def verify_site(url, expected_build, opener):
    def get(path):
        with opener.open(url + path, timeout=10) as response:
            return response.read()

    if json.loads(get("/health")).get("status") != "ok":
        raise RuntimeError("Health check failed.")
    if json.loads(get("/api/version")).get("build_name") != expected_build:
        raise RuntimeError("The gateway did not serve the expected build.")
    if TITLE not in get("/"):
        raise RuntimeError("The delivery dashboard title is missing.")

    for path in PRIVATE_PATHS:
        try:
            get(path)
        except HTTPError as error:
            if error.code == 404:
                continue
            raise
        raise RuntimeError("Server-only path is accessible: " + path)

    request = Request(
        url + "/api/predict", data=json.dumps(DEMO_DELIVERY).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with opener.open(request, timeout=30) as response:
        prediction = json.load(response)
    minutes = prediction.get("predicted_delivery_time_minutes")
    if (prediction.get("model") != "LightGBM" or type(minutes) not in (int, float)
            or not math.isclose(minutes, EXPECTED_MINUTES, rel_tol=0, abs_tol=1e-9)):
        raise RuntimeError("The fictional delivery did not produce the expected LightGBM prediction.")
    return minutes


@contextmanager
def production_server():
    # Pass a pre-bound loopback socket so the check cannot collide with the live listener.
    with socket.create_server(("127.0.0.1", 0), backlog=64) as listener:
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        command = [
            sys.executable, "-B", "-m", "gunicorn", "--config", "deploy/gunicorn.conf.py",
            "--bind", f"fd://{listener.fileno()}",
        ]
        process = subprocess.Popen(command, cwd=ROOT, pass_fds=(listener.fileno(),))
    opener = build_opener(ProxyHandler({}))
    try:
        deadline = monotonic() + 45
        while process.poll() is None and monotonic() < deadline:
            try:
                with opener.open(url + "/health", timeout=1):
                    break
            except (OSError, URLError):
                sleep(0.2)
        else:
            raise RuntimeError("The candidate Gunicorn worker did not become healthy.")
        yield url, opener
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=155)


def verify_release(use_gunicorn=False):
    sys.path.insert(0, str(ROOT))
    expected_build = json.loads((ROOT / "build-info.json").read_text(encoding="utf-8"))["build_name"]
    if use_gunicorn:
        with production_server() as (url, opener):
            return expected_build, verify_site(url, expected_build, opener)

    from werkzeug.serving import make_server
    from foodcat.gateway import create_app

    # Verify all four artifacts load without running the expensive explanation algorithms.
    for module, filenames in (
        ("foodcat.inference", "final_model.joblib or feature_information.joblib"),
        ("foodcat.lime_explanation", "lime_artifacts.joblib"),
        ("foodcat.shap_explanation", "shap_artifacts.joblib"),
    ):
        try:
            import_module(module)
        except Exception as error:
            raise RuntimeError(f"Could not load {filenames}: {error}") from error
    server = make_server("127.0.0.1", 0, create_app())
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        return expected_build, verify_site(url, expected_build, build_opener(ProxyHandler({})))
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="check an existing gateway instead of starting the extracted release")
    parser.add_argument("--expected-build", help="build name required when checking an existing gateway")
    parser.add_argument("--gunicorn", action="store_true", help="start the extracted release using the Linux production settings")
    args = parser.parse_args()
    if bool(args.url) != bool(args.expected_build):
        parser.error("--url and --expected-build must be provided together")
    if args.gunicorn and (args.url or sys.platform != "linux"):
        parser.error("--gunicorn requires an extracted release on Linux")
    try:
        if args.url:
            url = args.url.rstrip("/")
            if urlsplit(url).scheme not in ("http", "https"):
                parser.error("--url must use HTTP or HTTPS")
            build = args.expected_build
            minutes = verify_site(url, build, build_opener())
        else:
            build, minutes = verify_release(use_gunicorn=args.gunicorn)
    except (ImportError, KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Smoke check failed: {error}") from error

    print(f"{build}: health, version, dashboard and artifact privacy verified. LightGBM predicted {minutes:.6f} minutes.")


if __name__ == "__main__":
    main()
