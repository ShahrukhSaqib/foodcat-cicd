"""Tests for the CI/CD part: the version that the live site shows, the build zip, the launcher
settings that the AWS server uses, and the files that the server installs."""
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

import run_local
from deploy import build as builder
from foodcat.gateway import create_app
from foodcat.version import build_info, read_version

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
FIXED_TIME = datetime(2026, 11, 22, 10, 0, 0, tzinfo=timezone.utc)


def small_project(root, version="2.5"):
    """A tiny copy of the project layout, enough for the build script."""
    root.mkdir(parents=True)
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (root / "requirements.txt").write_text("Flask\n", encoding="utf-8")
    (root / "run_local.py").write_text("print('hi')\n", encoding="utf-8")
    for name in builder.INCLUDE:
        path = root / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            if name in builder.ARTIFACT_SHA256:
                shutil.copyfile(ROOT / name, path)
            else:
                path.write_text("", encoding="utf-8")
    return root


# ---------------------------------------------------------------- the version on the live site

def test_the_version_file_holds_a_plain_version_number():
    assert re.fullmatch(r"\d+\.\d+(\.\d+)?", read_version())


def test_a_copy_that_was_never_built_calls_itself_local(tmp_path):
    (tmp_path / "VERSION").write_text("2.5\n", encoding="utf-8")
    assert build_info(tmp_path) == {"version": "2.5", "build": "local", "commit": "", "built_at": "", "build_name": "local"}


def test_the_build_file_says_which_build_is_running(tmp_path):
    (tmp_path / "VERSION").write_text("2.5\n", encoding="utf-8")
    saved = {"version": "2.6", "build": "41", "commit": "abc1234", "built_at": "2026-11-22T10:00:00Z", "build_name": "build-v2.6-41"}
    (tmp_path / "build-info.json").write_text(json.dumps(saved), encoding="utf-8")
    assert build_info(tmp_path) == saved


def test_a_broken_build_file_or_a_missing_version_does_not_stop_the_site(tmp_path):
    (tmp_path / "build-info.json").write_text("{not json", encoding="utf-8")
    assert build_info(tmp_path)["version"] == "unknown" and build_info(tmp_path)["build"] == "local"


def test_the_gateway_tells_everybody_which_build_is_live():
    reply = create_app().test_client().get("/api/version")
    assert reply.status_code == 200
    assert set(reply.get_json()) == {"version", "build", "commit", "built_at", "build_name"}
    assert reply.get_json()["version"] == read_version()
    assert reply.headers["Cache-Control"] == "no-store"


def test_the_page_prints_the_live_version_as_plain_text():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert 'id="version"' in page
    assert 'fetch("/api/version")' in script and "document.createTextNode(versionText(version))" in script
    assert ".foot-version" in (ROOT / "web" / "style.css").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the build zip (step 5)

def test_the_build_zip_holds_what_the_server_needs_and_nothing_else(tmp_path):
    target, info = builder.build(tmp_path, "7", "0123456789abcdef", now=FIXED_TIME)
    version = read_version()
    assert target.name == "build-v%s-7.zip" % version
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        packed_info = json.loads(archive.read("build-info.json"))
        assert archive.testzip() is None
        for artifact, expected in builder.ARTIFACT_SHA256.items():
            assert hashlib.sha256(archive.read(artifact)).hexdigest() == expected
    for needed in ("run_local.py", "requirements.txt", "VERSION", "build-info.json", "foodcat/gateway.py",
                   "foodcat/version.py", "web/index.html", "web/app.js", "deploy/install_build.sh",
                   "deploy/pull_latest_build.sh", "deploy/foodcat.service"):
        assert needed in names, needed
    assert names == [*builder.INCLUDE, "build-info.json"]
    assert packed_info == info == {"version": version, "build": "7", "commit": "0123456",
                                   "built_at": "2026-11-22T10:00:00Z", "build_name": "build-v%s-7" % version}


def test_the_build_leaves_out_private_and_generated_files(tmp_path):
    root = small_project(tmp_path / "project")
    private = [
        "foodcat/__pycache__/app.pyc", "foodcat/orders.db", "reference/notebook.ipynb",
        "web/private-debug.json", "web/.env", ".env", ".venv/pyvenv.cfg",
        "data/foodcat-held-out-verification.json", "ml_artifacts/training.csv",
    ]
    for name in private:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not for the release")
    target, _ = builder.build(tmp_path / "out", "3", root=root)
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == [*builder.INCLUDE, "build-info.json"]
        assert set(private).isdisjoint(archive.namelist())


def test_the_build_rejects_a_modified_artifact(tmp_path):
    root = small_project(tmp_path / "project")
    (root / "ml_artifacts" / "final_model.joblib").write_bytes(b"unexpected contents")
    with pytest.raises(SystemExit, match="SHA-256 mismatch for ml_artifacts/final_model.joblib"):
        builder.build(tmp_path / "out", "3", root=root)
    assert not (tmp_path / "out").exists()


def test_code_that_does_not_compile_never_reaches_s3(tmp_path):
    root = small_project(tmp_path / "project")
    (root / "foodcat" / "gateway.py").write_text("def broken(:\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="does not compile"):
        builder.build(tmp_path / "out", "3", root=root)
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize("version, number, commit, problem", [
    ("1.x", "3", "", "VERSION must look like"),
    ("1.0", "3; rm -rf /", "", "whole number"),
    ("1.0", "3", "not-a-commit", "does not look like a git commit"),
])
def test_the_build_refuses_odd_input(tmp_path, version, number, commit, problem):
    root = small_project(tmp_path / "project", version=version)
    with pytest.raises(SystemExit, match=problem):
        builder.build(tmp_path / "out", number, commit, root=root)


def test_the_build_tells_github_actions_the_names_it_used(tmp_path, monkeypatch, capsys):
    outputs = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    builder.main(["--build-number", "12", "--commit", "abcdef1234567", "--out", str(tmp_path / "dist")])
    name = "build-v%s-12" % read_version()
    assert outputs.read_text(encoding="utf-8").splitlines() == ["zip_name=%s.zip" % name, "build_name=%s" % name]
    assert "Built " in capsys.readouterr().out
    assert (tmp_path / "dist" / (name + ".zip")).is_file()


# ---------------------------------------------------------------- the server (steps 7 and 8)

def test_the_launcher_stays_on_this_computer_unless_told_otherwise():
    args = run_local.parse_args([])
    assert (args.host, args.port, args.data_dir) == ("127.0.0.1", 8000, None)


def test_launcher_runs_only_the_gateway_with_explicit_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "argv", ["run_local.py", "--host", "0.0.0.0", "--port", "80",
                                      "--data-dir", "/var/lib/foodcat"])
    monkeypatch.setattr(run_local.gateway, "main", lambda **kwargs: calls.append(kwargs))
    run_local.main()
    assert calls == [{"host": "0.0.0.0", "port": 80}]


def test_the_service_runs_one_threaded_gunicorn_worker_on_the_existing_port():
    from runpy import run_path

    unit = (DEPLOY / "foodcat.service").read_text(encoding="utf-8")
    assert "\nUser=foodcat\n" in unit and "\nAmbientCapabilities=CAP_NET_BIND_SERVICE\n" in unit
    assert "\nKillMode=mixed\n" in unit and "\nNoNewPrivileges=true\n" in unit
    command = shlex.split(re.search(r"^ExecStart=(.+)$", unit, re.M).group(1))
    assert command == ["/opt/foodcat/current/.venv/bin/gunicorn", "--config", "deploy/gunicorn.conf.py"]
    settings = run_path(str(ROOT / command[2]))
    assert settings["wsgi_app"] == "foodcat.gateway:create_app()"
    assert settings["bind"] == "0.0.0.0:80"
    assert (settings["workers"], settings["worker_class"], settings["threads"]) == (1, "gthread", 4)
    stop_timeout = int(re.search(r"^TimeoutStopSec=(\d+)$", unit, re.M).group(1))
    assert stop_timeout > settings["graceful_timeout"] > settings["timeout"]


def test_the_pipeline_fills_in_both_settings_of_the_pull_script():
    script = (DEPLOY / "pull_latest_build.sh").read_text(encoding="utf-8").splitlines()
    assert script.count("export AWS_DEFAULT_REGION=''") == 1 and script.count("BUCKET=''") == 1
    workflow = (ROOT / ".github" / "workflows" / "cicd.yml").read_text(encoding="utf-8")
    assert "s|^export AWS_DEFAULT_REGION=''$|" in workflow and "s|^BUCKET=''$|" in workflow


def test_the_health_check_reads_the_same_name_that_the_build_writes():
    script = (DEPLOY / "install_build.sh").read_text(encoding="utf-8")
    assert "CHECK_URL=http://127.0.0.1/api/version" in script and '["build_name"]' in script
    assert '.get("build_name")' in script


def test_install_verifies_candidate_before_switching_production():
    script = (DEPLOY / "install_build.sh").read_text(encoding="utf-8")
    preflight = script.index('runuser -u foodcat -- "$DEST/.venv/bin/python" -B "$DEST/deploy/smoke.py" --gunicorn')
    assert preflight < script.index('install -m 644 "$DEST/deploy/foodcat.service" "$UNIT"')
    assert preflight < script.index('ln -sfn "$DEST" "$APP/current"')
    assert script.index('install -m 644 "$PREVIOUS/deploy/foodcat.service" "$UNIT"') < script.index('systemctl start foodcat')


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="needs a Linux shell")
@pytest.mark.parametrize("name", ["pull_latest_build.sh", "install_build.sh"])
def test_the_server_scripts_are_valid_bash(name):
    result = subprocess.run(["bash", "-n", str(DEPLOY / name)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
