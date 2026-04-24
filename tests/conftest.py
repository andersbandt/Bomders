from __future__ import annotations

from pathlib import Path

import pytest

from app import create_app
from app.db import db

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def app():
    app = create_app("app.config.TestConfig")
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def fixtures_dir() -> Path:
    return FIXTURES
