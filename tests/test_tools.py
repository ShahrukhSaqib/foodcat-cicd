"""Test the service utilities retained in the repository."""
import io
import sys
import threading

import pytest

from foodcat import common


def test_logging_survives_a_console_that_cannot_show_the_text(monkeypatch):
    ascii_only = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stdout", ascii_only)
    common.log("user", "new customer signed up: عائشہ")   # an Urdu name must not break a request
    ascii_only.flush()


def test_a_worker_loop_survives_an_error_and_keeps_going(monkeypatch, capsys):
    monkeypatch.setattr(common.time, "sleep", lambda seconds: None)
    calls = []

    def step():
        calls.append(len(calls))
        if len(calls) == 1:
            raise ValueError("one bad message")
        if len(calls) == 2:
            return 1
        raise SystemExit  # the only way to stop an endless loop in a test

    with pytest.raises(SystemExit):
        common.loop_forever(step)
    assert calls == [0, 1, 2]
    assert "unexpected error" in capsys.readouterr().out


def test_the_queue_folder_can_be_set_apart_from_the_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("FOODCAT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("FOODCAT_QUEUE_DIR", raising=False)
    assert common.queue_dir() == common.data_dir() == (tmp_path / "data").resolve()
    monkeypatch.setenv("FOODCAT_QUEUE_DIR", str(tmp_path / "queues"))
    assert common.queue_dir() == (tmp_path / "queues").resolve() and (tmp_path / "queues").is_dir()


def test_run_starts_the_worker_and_listens_where_the_settings_say(monkeypatch):
    started = threading.Event()
    seen = {}

    class FakeApp:
        def run(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.setenv("PORT", "5999")
    common.run(FakeApp(), 5001, worker=started.set)
    assert started.wait(2)
    assert seen == {"host": "127.0.0.1", "port": 5999, "threaded": True, "debug": False}
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.delenv("PORT")
    common.run(FakeApp(), 5001)
    assert seen["host"] == "0.0.0.0" and seen["port"] == 5001
