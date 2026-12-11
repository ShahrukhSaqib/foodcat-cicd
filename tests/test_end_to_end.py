"""Exercise prediction and artifact loading from the release ZIP."""

import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from deploy.build import build


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    directory = tmp_path_factory.mktemp("release")
    zip_path, _ = build(directory, "17")
    return zip_path


def smoke_release(release, directory, invalid_artifact=None):
    with ZipFile(release) as archive:
        archive.extractall(directory)
    if invalid_artifact:
        (directory / invalid_artifact).write_bytes(b"invalid Joblib artifact")
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, "-B", str(directory / "deploy" / "smoke.py")],
        cwd=directory, env=env, capture_output=True, text=True, timeout=45,
    )


def test_extracted_release_loads_artifacts_and_predicts_over_http(release, tmp_path):
    result = smoke_release(release, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "artifact privacy verified" in result.stdout
    assert "LightGBM predicted 29.742744 minutes" in result.stdout


def test_smoke_fails_if_an_explanation_artifact_cannot_be_unpickled(release, tmp_path):
    result = smoke_release(release, tmp_path, invalid_artifact=Path("ml_artifacts/shap_artifacts.joblib"))
    assert result.returncode != 0
    assert "shap_artifacts.joblib" in result.stderr
    assert "LightGBM predicted" not in result.stdout
