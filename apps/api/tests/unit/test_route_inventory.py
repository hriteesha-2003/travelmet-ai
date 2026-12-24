"""The security inventory covers every API operation (§16.2, §16.10, T-135).

The cross-user test (tests/integration/test_cross_user_mongodb.py) is only as good
as its list. This test fails when a route is added, renamed or removed without the
list changing too, and checks the rules the list implies: every operation that names
a resource is OWNED, and everything not PUBLIC needs a bearer token.
"""

import importlib
import re

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import get_db
from app.main import create_app
from tests.conftest import FakeDb
from tests.security import inventory
from tests.security.inventory import Operation

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("j" * 64))
APP = create_app(SETTINGS)
SPEC = APP.openapi()
OPERATIONS: dict[Operation, dict[str, object]] = {
    (method.upper(), path): op for path, ops in SPEC["paths"].items() for method, op in ops.items()
}


def test_every_operation_is_listed_once() -> None:
    groups = [inventory.PUBLIC, inventory.SIGNED_IN, inventory.OWNER_LISTS, inventory.OWNED]
    assert sum(len(g) for g in groups) == len(inventory.ALL), "an operation is in two groups"
    assert set(OPERATIONS) - inventory.ALL == set(), "unlisted: add to tests/security/inventory.py"
    assert inventory.ALL - set(OPERATIONS) == set(), "listed but gone: remove it from the inventory"


def test_every_operation_naming_a_resource_is_owned() -> None:
    with_id = {op for op in OPERATIONS if re.search(r"\{\w+_id\}", op[1])}
    assert with_id == set(inventory.OWNED)


def test_every_owned_write_has_a_body_that_passes_validation() -> None:
    writes = {op for op in inventory.OWNED if op[0] != "GET" and "requestBody" in OPERATIONS[op]}
    assert writes == set(inventory.BODIES)


@pytest.mark.parametrize("op", sorted(inventory.ALL - inventory.PUBLIC))
def test_everything_but_public_declares_the_bearer_token(op: Operation) -> None:
    assert OPERATIONS[op].get("security"), f"{op} doesn't declare HTTPBearer"


@pytest.mark.parametrize("op", sorted(inventory.ALL - inventory.PUBLIC))
def test_everything_but_public_is_401_without_a_token(op: Operation) -> None:
    app = create_app(SETTINGS)
    app.dependency_overrides[get_db] = lambda: FakeDb()
    method, template = op
    path = re.sub(r"\{\w+\}", str(ObjectId()), template)
    response = TestClient(app).request(method, path, json=inventory.BODIES.get(op))
    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "auth_required"


def test_every_write_has_a_test_that_the_demo_cannot_make_it() -> None:
    """§16.2, T-412: the demo is read-only. Sign-in and sign-out are not writes."""
    writes = {op for op in OPERATIONS if op[0] != "GET"} - inventory.PUBLIC
    assert set(inventory.DEMO_REFUSED) == writes
    for ref in inventory.DEMO_REFUSED.values():
        module, name = ref.split(":")
        assert callable(getattr(importlib.import_module(module), name, None)), f"missing: {ref}"
