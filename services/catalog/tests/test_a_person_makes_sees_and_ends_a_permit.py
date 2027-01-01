"""A person gives a machine account a permit, and it is seen and ended by those who may.

The estate has two projects of one warehouse and one table each. `carol` reads both tables, `ann` and `ben` administer one
project each, and `root` the estate.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest

from catalog.services import permits
from lakehouse.governed.audit import AUDIT_LOGGER
from tests.app_state import app_of
from tests.control_emitter_double import ControlEmitterDouble
from tests.governed_catalog import GovernedCatalog
from tests.postgres_server import PostgresDatabase


PERMITS = "/management/v1/permits"
AGENT = "dex-client~agent"
ORDERS, CASES = "wh-acme$sales$orders", "wh-umbra$legal$cases"
UNKNOWN = "00000000-0000-4000-8000-000000000009"

type Administered = tuple[GovernedCatalog, ControlEmitterDouble]


@pytest.fixture
def estate(administered: Administered, caplog: pytest.LogCaptureFixture) -> Administered:
    catalog, told = administered
    for project, admin, table in (("acme", "ann", ORDERS), ("umbra", "ben", CASES)):
        warehouse, namespace, _ = table.split("$")
        catalog.ok("/management/v1/projects", "root", json={"id": project})
        catalog.serve_warehouse({"id": warehouse, "project": project})
        catalog.store.write((f"project:{project}", "project", f"warehouse:{warehouse}"), (catalog.person(admin), "admin", f"project:{project}"))
        catalog.ok(f"/v1/namespace/{warehouse}${namespace}/create", "root", json={})
        catalog.create_table("root", table)
        catalog.ok(f"/management/v1/table/{table}/access/grant", "root", json={"user": "dex~carol", "relation": "reader"})
    told.events.clear()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    return administered


def _object(name: str, rung: str = "reader", kind: str = "table") -> dict[str, str]:
    return {"kind": kind, "id": name, "rung": rung}


def _asked(*objects: dict[str, str], account: str = AGENT, ends_in: timedelta = timedelta(hours=1)) -> dict[str, Any]:
    return {"account": account, "objects": list(objects), "ends_at": (datetime.now(UTC) + ends_in).isoformat()}


def _get(catalog: GovernedCatalog, user: str, path: str = "", **params: str) -> Any:  # noqa: ANN401 — an httpx Response
    return catalog.client.get(f"{PERMITS}{path}", params=params, headers=catalog.bearer(user))


def _end(catalog: GovernedCatalog, user: str, permit: str) -> Any:  # noqa: ANN401 — an httpx Response
    return catalog.client.post(f"{PERMITS}/{permit}/end", headers=catalog.bearer(user))


def _offboard(catalog: GovernedCatalog, principal: str) -> Any:  # noqa: ANN401 — an httpx Response
    return catalog.client.delete(f"/management/v1/access/principals/{principal}", headers=catalog.bearer("root"))


def _trail(caplog: pytest.LogCaptureFixture, *fields: str) -> list[tuple[object, ...]]:
    """The named `audit.*` fields of every record of a permit, or of a refusal by a grant, in order."""
    records = [r.__dict__ for r in caplog.records if r.name == AUDIT_LOGGER]
    wanted = [r for r in records if str(r["audit.action"]).startswith("permit_") or (r["audit.action"], r["audit.outcome"]) == ("authz", "deny")]
    return [tuple(r.get(f"audit.{field}") for field in fields) for r in wanted]


def test_a_permit_keeps_its_objects_and_their_names_as_they_were_when_it_was_made(estate: Administered, caplog: pytest.LogCaptureFixture) -> None:
    """A name somebody gives the table later may be one the person has no right to be told."""
    catalog, told = estate
    asked = _asked(_object(ORDERS), _object("wh-umbra$legal$cases", "describer"))
    keyed = {"Idempotency-Key": str(uuid.uuid4())}
    table = catalog.uuid("table", ORDERS, "root")

    made = catalog.ok(PERMITS, "carol", json=asked, headers=keyed)
    assert catalog.ok(PERMITS, "carol", json=asked, headers=keyed) == made, "a resend under its key makes no second permit"
    catalog.ok(f"/v1/table/{ORDERS}/rename", "root", json={"new_table_name": "secret", "new_namespace_id": ["wh-acme", "sales"]})

    read = _get(catalog, "carol", f"/{made['id']}").json()
    assert read == made
    assert (read["person"], read["account"], read["state"], read["ended"], read["objects_not_shown"]) == ("dex~carol", AGENT, "standing", None, 0)
    assert read["objects"] == [
        {"kind": "table", "uuid": table, "name": ORDERS, "rung": "reader"},
        {"kind": "table", "uuid": catalog.uuid("table", CASES, "root"), "name": CASES, "rung": "describer"},
    ]
    assert datetime.fromisoformat(read["ends_at"]) == datetime.fromisoformat(asked["ends_at"])
    later = catalog.ok(PERMITS, "carol", json=_asked(_object(CASES)))
    first = _get(catalog, "carol", limit="1").json()
    second = _get(catalog, "carol", limit="1", page_token=first["page_token"]).json()
    assert ([p["id"] for p in first["permits"]], second) == ([later["id"]], {"permits": [made], "page_token": None})
    assert _trail(caplog, "action", "outcome", "subject", "account", "resource")[0] == (
        "permit_make",
        "success",
        "dex~carol",
        AGENT,
        f"permit:{made['id']}",
    )
    [event, _] = [e for e in told.events if e.object_type == "permit"]
    assert (event.action, event.object_id, event.actor) == ("permit_made", f"permit:{made['id']}", "user:dex~carol")
    assert event.extra["subject"] == "user:dex~carol"


@pytest.mark.parametrize(
    ("asked", "answer", "at", "recorded"),
    [
        pytest.param(lambda: _asked(_object(ORDERS, "writer")), (403, 15), ("objects", 0), ("authz", None), id="a-rung-the-person-does-not-hold"),
        pytest.param(
            lambda: _asked(_object(CASES), _object("wh-acme$sales$gone")), (404, 4), ("objects", 1), ("authz", "no_such_object"), id="a-name-nothing-holds"
        ),
        pytest.param(lambda: _asked(_object("wh-none$a$b")), (403, 15), ("objects", 0), ("authz", "no_such_object"), id="a-warehouse-that-is-not-there"),
        pytest.param(
            lambda: _asked(_object(ORDERS), _object("wh-acme", kind="namespace")),
            (400, 13),
            ("objects", 1),
            ("permit_make", "outside_a_namespace"),
            id="a-whole-warehouse",
        ),
        pytest.param(lambda: _asked(_object("a$$b")), (400, 13), ("objects", 0), ("permit_make", "not_a_name"), id="no-name"),
        pytest.param(
            lambda: _asked(_object(ORDERS), _object(ORDERS, "describer")), (400, 13), ("objects", 1), ("permit_make", "named_twice"), id="one-object-twice"
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), account="dex~bob"), (400, 13), ("account", None), ("permit_make", "not_a_machine_account"), id="to-a-person"
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), account="agent"), (400, 13), ("account", None), ("permit_make", "not_a_machine_account"), id="to-no-principal"
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), ends_in=timedelta(minutes=-1)),
            (400, 13),
            ("ends_at", None),
            ("permit_make", "ends_in_the_past"),
            id="already-over",
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), ends_in=timedelta(hours=25)), (400, 13), ("ends_at", None), ("permit_make", "ends_too_late"), id="past-a-day"
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), account="dex-client~gone"),
            (400, 13),
            ("account", None),
            ("permit_make", "account_offboarded"),
            id="to-an-offboarded-account",
        ),
        pytest.param(
            lambda: _asked(_object(ORDERS), _object("wh-quiet$notes", kind="namespace")),
            (403, 15),
            ("objects", 1),
            ("permit_make", "warehouse_deactivated"),
            id="in-a-deactivated-warehouse",
        ),
    ],
)
def test_a_permit_is_refused_whole_and_the_refusal_is_recorded(  # noqa: PLR0913 — the fixtures and the case
    estate: Administered,
    caplog: pytest.LogCaptureFixture,
    asked: Callable[[], dict[str, Any]],
    answer: tuple[int, int],
    at: tuple[str, int | None],
    recorded: tuple[str, str | None],
) -> None:
    """The answer names the field at fault, and for an object its place. One refused by a grant reads like one not there."""
    catalog, _ = estate
    catalog.store.write(("user:dex-client~gone", "reader", "warehouse:wh-acme"))
    assert _offboard(catalog, "dex-client~gone").status_code == 200
    catalog.serve_warehouse({"id": "wh-quiet", "project": "acme"})
    catalog.store.write(("project:acme", "project", "warehouse:wh-quiet"), ("user:dex~carol", "reader", "warehouse:wh-quiet"))
    catalog.ok("/v1/namespace/wh-quiet$notes/create", "root", json={})
    catalog.ok("/management/v1/warehouses/wh-quiet/deactivate", "root")

    refused = catalog.client.post(PERMITS, json=asked(), headers=catalog.bearer("carol"))

    told = refused.json()
    assert (refused.status_code, told["code"]) == answer, refused.text
    refusal = "not_held" if recorded[0] == "authz" else recorded[1]
    assert (told.get("permit_field"), told.get("permit_object"), told.get("permit_refusal")) == (*at, refusal)
    assert _trail(caplog, "action", "outcome", "subject", "reason") == [(recorded[0], "deny", "dex~carol", recorded[1])]
    assert _get(catalog, "carol").json()["permits"] == []


@pytest.mark.parametrize(
    ("standing", "one_more", "reason", "field", "told"),
    [
        pytest.param(
            [("carol", AGENT), ("carol", "dex-client~two")],
            "dex-client~three",
            "person_at_limit",
            None,
            "you have 2 permits standing, the most one person may have: end one, or wait until one runs out",
            id="the-persons",
        ),
        pytest.param(
            [("ann", AGENT), ("ann", AGENT), ("carol", AGENT)],
            AGENT,
            "account_at_limit",
            "account",
            "the account has as many permits standing as one account may: end one of yours that it no longer needs, or wait until one runs out",
            id="the-accounts",
        ),
    ],
)
def test_a_permit_past_the_most_that_may_stand_is_refused_until_one_ends(  # noqa: PLR0913 — the fixtures and the case
    estate: Administered,
    catalog_database: PostgresDatabase,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    standing: list[tuple[str, str]],
    one_more: str,
    reason: str,
    field: str | None,
    told: str,
) -> None:
    """A permit that ran out does not count, though nothing marks it ended."""
    catalog, _ = estate
    monkeypatch.setattr(permits, "MOST_OF_A_PERSON", 2)
    monkeypatch.setattr(permits, "MOST_OF_AN_ACCOUNT", 3)
    with psycopg.connect(catalog_database.url, autocommit=True) as superuser:
        superuser.execute(
            "INSERT INTO sjobod.permits (id, person, account, made_at, ends_at) "
            "VALUES (gen_random_uuid(), 'dex~carol', %s, now() - interval '2 hours', now() - interval '1 hour')",
            (AGENT,),
        )
    made = [catalog.ok(PERMITS, person, json=_asked(_object(ORDERS), account=account))["id"] for person, account in standing]

    refused = catalog.client.post(PERMITS, json=_asked(_object(ORDERS), account=one_more), headers=catalog.bearer("carol"))

    assert (refused.status_code, refused.json()["code"], refused.json()["detail"]) == (400, 13, told)
    assert (refused.json().get("permit_field"), refused.json().get("permit_refusal")) == (field, reason)
    assert _trail(caplog, "action", "outcome", "subject", "account", "reason")[-1] == ("permit_make", "deny", "dex~carol", one_more, reason)
    assert _end(catalog, "carol", made[-1]).status_code == 200
    catalog.ok(PERMITS, "carol", json=_asked(_object(ORDERS), account=one_more))


def test_a_person_who_was_offboarded_makes_no_permit(estate: Administered, caplog: pytest.LogCaptureFixture) -> None:
    """Their token is valid until it expires, and a grant made since the offboarding holds."""
    catalog, _ = estate
    assert _offboard(catalog, "dex~carol").status_code == 200
    catalog.ok(f"/management/v1/table/{ORDERS}/access/grant", "root", json={"user": "dex~carol", "relation": "reader"})

    refused = catalog.client.post(PERMITS, json=_asked(_object(ORDERS)), headers=catalog.bearer("carol"))

    told = refused.json()
    assert (refused.status_code, told["code"], told["permit_refusal"], told.get("permit_field")) == (403, 15, "person_offboarded", None)
    assert _trail(caplog, "action", "outcome", "reason") == [("permit_make", "deny", "person_offboarded")]


@pytest.mark.parametrize(
    ("ending", "by", "how"),
    [
        pytest.param(lambda catalog, permit: _end(catalog, "carol", permit), "carol", "person", id="the-person"),
        pytest.param(lambda catalog, permit: _end(catalog, "ann", permit), "ann", "administrator", id="a-projects-administrator"),
        pytest.param(lambda catalog, permit: _end(catalog, "root", permit), "root", "administrator", id="the-estate-admin"),
        pytest.param(lambda catalog, _: _offboard(catalog, "dex~carol"), "root", "offboarding", id="offboarding-the-person"),
        pytest.param(lambda catalog, _: _offboard(catalog, AGENT), "root", "offboarding", id="offboarding-the-account"),
    ],
)
def test_a_permit_ends_once_and_the_first_ending_stands(
    estate: Administered, caplog: pytest.LogCaptureFixture, ending: Callable[[GovernedCatalog, str], Any], by: str, how: str
) -> None:
    catalog, told = estate
    permit = catalog.ok(PERMITS, "carol", json=_asked(_object(ORDERS)))["id"]
    caplog.clear()
    told.events.clear()

    answer = ending(catalog, permit)
    assert answer.status_code == 200, answer.text
    ended = _get(catalog, "root", f"/{permit}").json()
    # Everything that could bring it back: a second ending, and the person's and the account's grants made again.
    assert _end(catalog, "root", permit).json() == ended
    catalog.ok(f"/management/v1/table/{ORDERS}/access/grant", "root", json={"user": "dex~carol", "relation": "reader"})

    assert _get(catalog, "root", f"/{permit}").json() == ended
    assert (ended["state"], ended["ended"]["how"], ended["ended"]["by"]) == ("ended", how, f"dex~{by}")
    assert datetime.fromisoformat(ended["ended"]["at"]) < datetime.fromisoformat(ended["ends_at"])
    assert [r for r in _trail(caplog, "action", "outcome", "subject", "person", "account", "reason") if r[0] == "permit_end"] == [
        ("permit_end", "success", f"dex~{by}", "dex~carol", AGENT, how)
    ]
    assert [(e.object_id, e.actor, e.extra["subject"], e.extra["how"]) for e in told.events if e.action == "permit_ended"] == [
        (f"permit:{permit}", f"user:dex~{by}", "user:dex~carol", how)
    ]


def test_a_permit_is_seen_by_its_person_and_by_who_administers_a_project_in_it(
    estate: Administered,
    dex_issuer: Any,  # noqa: ANN401 — the root conftest's DexIssuer
) -> None:
    """Each administrator is told only of the objects in a project they administer, and nobody else that the permit exists."""
    catalog, _ = estate
    both = catalog.ok(PERMITS, "carol", json=_asked(_object(ORDERS), _object(CASES)))
    acme = catalog.ok(PERMITS, "carol", json=_asked(_object(ORDERS)))
    machine = {"Authorization": f"Bearer {dex_issuer.mint_client('agent', audience='lance-catalog')}"}

    def names(permit: dict[str, Any]) -> list[str]:
        return [o["name"] for o in permit["objects"]]

    of_umbra = _get(catalog, "ben", project="umbra").json()["permits"]
    assert [(p["id"], names(p), p["objects_not_shown"]) for p in of_umbra] == [(both["id"], [CASES], 1)]
    assert _get(catalog, "ben", f"/{both['id']}").json() == of_umbra[0]
    assert [names(p) for p in _get(catalog, "ann", project="acme").json()["permits"]] == [[ORDERS], [ORDERS]]
    assert _get(catalog, "root", everyone="true").json()["permits"] == [acme, both]

    assert catalog.client.get("/management/v1/me", headers=catalog.bearer("carol", name="Carol Ceder")).status_code == 200
    catalog.ok("/management/v1/projects", "root", json={"id": "other"})
    catalog.store.write((catalog.person("olle"), "admin", "project:other"), (catalog.person("sam"), "security_admin", "project:acme"))
    told = {who: catalog.ok("/management/v1/principals/names", who, json={"keys": ["dex~carol"]})["names"][0]["display_name"] for who in ("ann", "sam", "olle")}
    assert told == {"ann": "Carol Ceder", "sam": None, "olle": None}, "her name is told to those alone who are told of her permit"

    def refusal(answer: Any) -> tuple[int, int, str]:  # noqa: ANN401 — an httpx Response
        return answer.status_code, answer.json()["code"], answer.json()["detail"].replace(acme["id"], "<id>").replace(UNKNOWN, "<id>")

    hidden = [ask(catalog, user, permit) for user, permit in (("ben", acme["id"]), ("mallory", acme["id"]), ("root", UNKNOWN)) for ask in (_read, _end)]
    assert {refusal(answer) for answer in hidden} == {(404, 1, "permit not found: <id>")}
    others = {"another project": _get(catalog, "ben", project="acme"), "no project": _get(catalog, "ben", project="none")}
    assert {name: answer.status_code for name, answer in others.items()} == {"another project": 404, "no project": 404}
    assert _get(catalog, "ann", everyone="true").status_code == 403
    assert _end(catalog, "ben", both["id"]).json()["ended"]["by"] == "dex~ben"
    told_to_others = [_get(catalog, user, f"/{both['id']}").json()["ended"] for user in ("carol", "ann")]
    assert [(ended["how"], ended["by"]) for ended in told_to_others] == [("administrator", None)] * 2
    by_machine = [
        catalog.client.post(PERMITS, json=_asked(_object(ORDERS)), headers=machine),
        catalog.client.get(PERMITS, headers=machine),
        catalog.client.get(f"{PERMITS}/{acme['id']}", headers=machine),
        catalog.client.post(f"{PERMITS}/{acme['id']}/end", headers=machine),
    ]
    assert [answer.status_code for answer in by_machine] == [403] * 4


def _read(catalog: GovernedCatalog, user: str, permit: str) -> Any:  # noqa: ANN401 — an httpx Response
    return _get(catalog, user, f"/{permit}")


def test_a_permit_that_ran_out_is_expired_and_its_row_goes_three_months_later(estate: Administered, catalog_database: PostgresDatabase) -> None:
    from catalog.api import permit_expiry
    from catalog.api.ticks import Tick
    from catalog.core.config import get_settings

    catalog, _ = estate
    old, recent = (catalog.ok(PERMITS, "carol", json=_asked(_object(ORDERS)))["id"] for _ in range(2))
    with psycopg.connect(catalog_database.url, autocommit=True) as owner:
        for permit, age in ((old, "92 days"), (recent, "90 days")):
            owner.execute(
                "UPDATE sjobod.permits SET made_at = made_at - %s::interval, ends_at = ends_at - %s::interval WHERE id = %s", (age, age, uuid.UUID(permit))
            )
    assert _end(catalog, "carol", old).json()["state"] == "expired", "a permit that ran out is not ended afterwards"

    assert catalog.client.portal is not None
    ticked = catalog.client.portal.call(permit_expiry.tick, Tick(app_of(catalog.client), get_settings()))

    assert (ticked.expired, [(p["id"], p["state"], p["ended"]) for p in _get(catalog, "carol").json()["permits"]]) == (1, [(recent, "expired", None)])
