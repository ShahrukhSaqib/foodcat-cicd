"""Shared test setup.

Two settings are made before any Food Cat code is imported:
  * SECRET_KEY, because the code refuses to run without one,
  * FOODCAT_VISIBILITY_TIMEOUT=0, so a message that was taken from a queue is available
    again at once. That lets the retry tests run without waiting for real seconds,
  * PASSWORD_ROUNDS=1000, so hashing a password takes a millisecond instead of a fraction of a second.
"""
import os

os.environ["SECRET_KEY"] = "pytest-only-secret-key-1234567890"
os.environ["FOODCAT_VISIBILITY_TIMEOUT"] = "0"
os.environ["PASSWORD_ROUNDS"] = "1000"  # real passwords use 600,000 rounds, which would make the tests slow for no benefit

import pytest  # noqa: E402

from foodcat import sqs  # noqa: E402
from foodcat.common import make_token  # noqa: E402

CLIFTON = (24.8138, 67.0300)
GULSHAN = (24.9215, 67.0920)
DHA = (24.8010, 67.0640)  # where Burger Lab is


@pytest.fixture
def folder(tmp_path):
    """A fresh, empty data folder for each test."""
    return str(tmp_path)


def as_user(user_id, role="customer"):
    """The headers the gateway would add after checking a token."""
    return {"X-User-Id": str(user_id), "X-User-Role": role}


def drain(folder, queue_name):
    """Take every message off a queue and return their bodies (for checking what was sent)."""
    queue = sqs.Queue(queue_name, folder)
    bodies = []
    while True:
        batch = queue.receive(10)
        if not batch:
            return bodies
        for message in batch:
            bodies.append(message.body)
            queue.delete(message)


@pytest.fixture
def expired_token():
    return make_token(1, "customer", ttl=-10)
