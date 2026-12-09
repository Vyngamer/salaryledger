"""Tests start from the plain demo seed: the stage demo's ready-made unsuccessful pay claim (seed.py,
SEED_DEMO_CLAIM) is left out unless a test turns it on."""
import pytest


@pytest.fixture(autouse=True)
def _no_seeded_claim(monkeypatch):
    monkeypatch.setenv("SEED_DEMO_CLAIM", "false")
