"""The build step of the pipeline: package Food Cat into one zip, ready for S3.

    python deploy/build.py --build-number 7 --commit 1a2b3c4d5e   (what GitHub Actions runs)
    python deploy/build.py                                         (on your own computer, build 'local')

The zip is called build-v<VERSION>-<build number>.zip, for example build-v1.1-7.zip. It holds only
what the server needs: the code, the web page, the launcher, requirements.txt, the deploy scripts and
a small build-info.json that says which version, build and commit it is. Tests, git files and local
data stay out. Every Python file is compiled first, so code that cannot even start never reaches S3.
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARTIFACT_SHA256 = {
    "ml_artifacts/feature_information.joblib": "f55b53f23bbd4027093fa223dbfab34a2e531f44d12fd6237620a788f891539c",
    "ml_artifacts/final_model.joblib": "ea3c34f94f6b9da26785359efef7e385dced1bc8f726c9bc2a2f97c58a338ef3",
    "ml_artifacts/lime_artifacts.joblib": "0ac57748d20b7475bde851f9c8d6b8091cc76e8249b65867319f7bdefe1fc89b",
    "ml_artifacts/shap_artifacts.joblib": "1fee1ae772975d29c3c4dcca35bb9ee989d5ad71663f984529aaa00085652f04",
}
INCLUDE = (
    "VERSION", "requirements.txt", "run_local.py",
    "foodcat/__init__.py", "foodcat/version.py", "foodcat/gateway.py", "foodcat/inference.py",
    "foodcat/lime_explanation.py", "foodcat/shap_explanation.py", "foodcat/explanation_comparison.py",
    "web/index.html", "web/style.css", "web/app.js", "web/delivery-demo.js", "web/lime-view.js",
    "web/shap-view.js", "web/comparison-view.js", "web/favicon.png", "web/logo.png",
    "web/logo-icon.png", "web/logo-stacked.png",
    "deploy/build.py", "deploy/install_build.sh", "deploy/pull_latest_build.sh", "deploy/foodcat.service",
    "deploy/smoke.py", "deploy/gunicorn.conf.py", *ARTIFACT_SHA256,
)


def files_to_pack(root=ROOT):
    """Every file that goes into the zip, in a fixed order."""
    root = Path(root).resolve()
    for entry in INCLUDE:
        path = root / entry
        if not path.is_file() or path.resolve() != path:
            raise SystemExit("Build stopped: %s must be a regular file in the release tree." % entry)
        yield path


def verify_artifact(data, name):
    if hashlib.sha256(data).hexdigest() != ARTIFACT_SHA256[name]:
        raise SystemExit("Build stopped: SHA-256 mismatch for %s." % name)


def check_python(files):
    """Compile every Python file in memory. A syntax error stops the build here."""
    for path in files:
        if path.suffix == ".py":
            try:
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
            except SyntaxError as problem:
                raise SystemExit("Build stopped: %s does not compile (%s)." % (path, problem))


def build(out_dir="dist", build_number="local", commit="", root=ROOT, now=None):
    """Make the zip and return (path of the zip, build information)."""
    root = Path(root).resolve()
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+(\.\d+){1,2}", version):
        raise SystemExit("Build stopped: VERSION must look like 1.0 or 1.0.1, not %r." % version)
    build_number = str(build_number)
    if not re.fullmatch(r"\d+|local", build_number):
        raise SystemExit("Build stopped: the build number must be a whole number, not %r." % build_number)
    commit = (commit or "")[:7]
    if commit and not re.fullmatch(r"[0-9a-f]{7}", commit):
        raise SystemExit("Build stopped: %r does not look like a git commit." % commit)

    files = list(files_to_pack(root))
    check_python(files)
    for artifact in ARTIFACT_SHA256:
        verify_artifact((root / artifact).read_bytes(), artifact)

    name = "build-v%s-%s" % (version, build_number)
    info = {
        "version": version,
        "build": build_number,
        "commit": commit,
        "built_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "build_name": name,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / (name + ".zip")
    # Stage beside the destination so the atomic move stays on the same filesystem
    # and the release inherits the output directory's access rules on Windows.
    with tempfile.NamedTemporaryFile(dir=out, suffix=".zip", delete=False) as staging:
        candidate = Path(staging.name)
    try:
        with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(root).as_posix())  # forward slashes, even on Windows
            archive.writestr("build-info.json", json.dumps(info, indent=2) + "\n")
        with zipfile.ZipFile(candidate) as archive:
            bad_entry = archive.testzip()
            if bad_entry is not None:
                raise SystemExit("Build stopped: ZIP integrity check failed for %s." % bad_entry)
            for artifact in ARTIFACT_SHA256:
                verify_artifact(archive.read(artifact), artifact)
                verify_artifact((root / artifact).read_bytes(), artifact)
        candidate.replace(target)
    finally:
        candidate.unlink(missing_ok=True)
    return target, info


def main(argv=None):
    parser = argparse.ArgumentParser(description="Package Food Cat into build-v<VERSION>-<build>.zip")
    parser.add_argument("--build-number", default="local", help="the GitHub Actions run number")
    parser.add_argument("--commit", default="", help="the git commit that is being built")
    parser.add_argument("--out", default="dist", help="folder for the zip (default: dist)")
    args = parser.parse_args(argv)

    target, info = build(args.out, args.build_number, args.commit)
    with zipfile.ZipFile(target) as archive:
        count = len(archive.namelist())
    print("Built %s (%d files, %.0f KB)" % (target.as_posix(), count, target.stat().st_size / 1024))
    print("Version %s, build %s, commit %s" % (info["version"], info["build"], info["commit"] or "none"))

    # GitHub Actions reads these values to name the artifact and to check the live site later.
    outputs = os.environ.get("GITHUB_OUTPUT")
    if outputs:
        with open(outputs, "a", encoding="utf-8") as handle:
            handle.write("zip_name=%s\n" % target.name)
            handle.write("build_name=%s\n" % info["build_name"])


if __name__ == "__main__":
    main()
