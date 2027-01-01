import os

import psycopg
import pytest

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres")


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from shop.api import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(client):
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute("TRUNCATE orders")
        yield c
