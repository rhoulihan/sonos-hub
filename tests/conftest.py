import pytest
from fastapi.testclient import TestClient

from sonos_hub.api import create_app
from sonos_hub.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, fake=True, db_path=str(tmp_path / "hub.db"))


@pytest.fixture
def client(settings):
    app = create_app(gateway=None, store=None, settings=settings)
    with TestClient(app) as c:
        yield c
