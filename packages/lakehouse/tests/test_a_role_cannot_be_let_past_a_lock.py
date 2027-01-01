"""The store refuses a role as who is let past a lock, or who decides about one: a project's administrator fills roles."""

from typing import Any

import pytest
from openfga_sdk.exceptions import ValidationException


@pytest.mark.parametrize(("relation", "obj"), [("cleared", "lock:pii"), ("upkeep", "lock:pii"), ("lock_manager", "project:p")])
def test_the_store_refuses_a_role_as(openfga_store: Any, relation: str, obj: str) -> None:
    openfga_store.write(("user:dex~alice", relation, obj))

    with pytest.raises(ValidationException, match="not an allowed type restriction"):
        openfga_store.write(("role:analyst#assignee", relation, obj))
