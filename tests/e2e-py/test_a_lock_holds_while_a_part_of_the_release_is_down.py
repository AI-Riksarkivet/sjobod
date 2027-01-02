"""The catalog is killed while locks change, and OpenFGA is stopped under one. Nobody it shuts out may be given a row.

The tests run only with `--chaos`, since they stop the release's services.
"""

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Literal

import bus
import chaos
import pytest
import requests
from byo_scenario import CONSUMER_USER, LIVE, REQUIRES, Identity, doors, ok
from chaos import Workload, until
from lance_namespace import ErrorCode
from lock_doors import Lock, ask, credential_for, make_namespace, tenant_with_locks
from refusals import body_of, problem_code
from scratch_tenant import Tenant


#: How long a stopped change may take once the catalog serves: the 30 s a step belongs to its request, the timer's period
#: of 30 s, and its tick.
SETTLED_WITHIN = 75.0
#: How many times the catalog may be killed before one kill leaves a change half way. A kill can fall between two.
KILLS = 5
#: How many locks change side by side for each kind of change.
LANES = 6
UNAVAILABLE = (503, ErrorCode.SERVICE_UNAVAILABLE)

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.phase1,
    pytest.mark.chaos,
    pytest.mark.skipif(not (LIVE and bus.NATS), reason=f"{REQUIRES}, and LANCE_E2E_NATS_URL (the bus)"),
]


@pytest.fixture(scope="module")
def tenant() -> Iterator[Tenant]:
    with tenant_with_locks() as made:
        yield made


class Lane:
    """One lock over a table of its own, switched between two states: its place laid and lifted, or `reader` let in and let go.

    `changes` holds the action of each change that took hold, in order.
    """

    def __init__(self, tenant: Tenant, reader: Identity, *, switches: Literal["place", "clearance"], number: int) -> None:
        self.switches = switches
        self.namespace = f"{tenant.project}$kill-{switches}-{number}"
        self.table = f"{self.namespace}$t"
        self.changes: list[str] = []
        self.lost = False
        self.reader = reader
        self._reads = doors(reader.bearer)
        self._manager = doors(tenant.admin.bearer)
        make_namespace(self._manager, self.namespace, {reader.principal: "reader", tenant.job.principal: "owner"})
        ok(ask(self._manager, self.table, "create"))
        self.lock = Lock(self._manager, tenant.project, f"{switches}-{number}")
        if switches == "clearance":
            ok(self.lock.place(self.namespace))

    def churn(self, stop: threading.Event) -> None:
        """Change the lock until `stop`, or until an answer is lost, reading the table after each answered change."""
        while not stop.is_set():
            try:
                answer = self._switch()
            except requests.RequestException:
                self.lost = True
                return
            if answer.status_code == 409:
                continue
            if answer.status_code != 200:
                self.lost = True
                return
            self.changes.append(self._next())
            try:
                read = ask(self._reads, self.table, "count_rows").status_code
            except requests.RequestException:
                return
            if read >= 500:
                return
            assert read == self.expected_read(), f"{self.table} answered its reader {read} after {self.changes}"

    def expected_read(self) -> int:
        """What the reader is answered when the last change stands."""
        switched_on = len(self.changes) % 2 == 1
        return 200 if switched_on == (self.switches == "clearance") else 403

    def read(self) -> int:
        return ask(self._reads, self.table, "count_rows").status_code

    def state(self) -> str | None:
        """The state of the row that the lane switches, or `None` where there is none."""
        rows = self.lock.shown()["places" if self.switches == "place" else "cleared"]
        return rows[0]["state"] if rows else None

    def is_settled(self) -> bool:
        return self.state() in {None, "locked", "held"}

    def take_stock(self) -> None:
        """Record the change whose answer was lost where it took hold. Call it once the lane is settled."""
        if (self.state() is not None) != (len(self.changes) % 2 == 1):
            assert self.lost, f"{self.lock.name} is not as its last answered change left it: {self.changes}"
            self.changes.append(self._next())
        self.lost = False

    def announced(self, since: datetime) -> list[str]:
        """The actions the bus holds about what the lane switched, oldest first. A repeat carries its event's id, by which a follower drops it."""
        about = f"label:{self.lock.uuid}" if self.switches == "place" else f"lock:{self.lock.uuid}"
        events = {message.envelope["id"]: message.event for message in bus.messages_since("CATALOG_CONTROL", since)}
        return [event["action"] for event in events.values() if event.get("object_id") == about and event["action"] in self._actions()]

    def _switch(self) -> requests.Response:
        on = len(self.changes) % 2 == 0
        if self.switches == "place":
            return (self.lock.place if on else self.lock.lift)(self.namespace)
        return (self.lock.let_in if on else self.lock.let_go)(self.reader.principal)

    def _actions(self) -> tuple[str, str]:
        return ("lock_placed", "lock_lifted") if self.switches == "place" else ("grant_added", "grant_revoked")

    def _next(self) -> str:
        return self._actions()[len(self.changes) % 2]


def _answering(holds: Callable[[], bool]) -> Callable[[], bool]:
    """`holds`, false while no answer comes."""

    def check() -> bool:
        try:
            return holds()
        except requests.RequestException:
            return False

    return check


def _serving() -> None:
    """Wait until the catalog has stayed in rotation past a whole readiness probe."""
    steady = chaos.readiness_period(chaos.CATALOG) + 2.0
    chaos.held(chaos.catalog_in_rotation, "the catalog did not stay in rotation", steady=steady)


def test_a_change_of_a_lock_stopped_by_a_kill_is_finished_and_announced_once_and_gives_nobody_a_row(tenant: Tenant) -> None:
    """Somebody who owns the tables and is never let in reads them all the time, through every kill and until all is settled."""
    started = datetime.now(UTC)
    reader, shut_out = Identity.person(CONSUMER_USER), doors(tenant.job.bearer)
    places = [Lane(tenant, reader, switches="place", number=number) for number in range(LANES)]
    clearances = [Lane(tenant, reader, switches="clearance", number=number) for number in range(LANES)]
    lanes, half_way, over = [*places, *clearances], list[str](), threading.Event()
    answered: set[int] = set()

    def read_without_clearance() -> None:
        while not over.wait(0.05):
            for lane in clearances:
                try:
                    answered.add(ask(shut_out, lane.table, "count_rows").status_code)
                except requests.RequestException:
                    continue

    with ThreadPoolExecutor(max_workers=len(lanes) + 1) as threads:
        watching = threads.submit(read_without_clearance)
        try:
            for _ in range(KILLS):
                stop = threading.Event()
                target = {lane.table: len(lane.changes) + 2 for lane in lanes}
                churning = [threads.submit(lane.churn, stop) for lane in lanes]
                try:
                    until(lambda target=target: all(len(lane.changes) >= target[lane.table] for lane in lanes), "a lock did not change", every=0.01)
                    chaos.killed(Workload(kind="deployment", name=chaos.CATALOG), container="catalog")
                finally:
                    stop.set()
                for lane in churning:
                    lane.result(timeout=chaos.SETTLE_SECONDS)
                until(_answering(lambda: bool(lanes[0].lock.shown())), "the catalog did not answer again", every=0.2)
                half_way += [f"{lane.lock.name}: {state}" for lane in lanes if (state := lane.state()) not in {None, "locked", "held"}]
                until(_answering(lambda: all(lane.is_settled() for lane in lanes)), "a stopped change was not finished", within=SETTLED_WITHIN)
                _serving()
                for lane in lanes:
                    lane.take_stock()
                    assert lane.read() == lane.expected_read(), f"{lane.table} does not answer as {lane.changes} left it"
                if half_way:
                    break
        finally:
            over.set()
        watching.result(timeout=chaos.SETTLE_SECONDS)

    assert half_way, f"none of {KILLS} kills left a change half way"
    assert 403 in answered
    assert 200 not in answered, "somebody whom no lock let in was given the count of a locked table's rows"
    until(
        lambda: all(len(lane.announced(started)) >= len(lane.changes) for lane in lanes),
        "a change was not announced",
        every=5,
    )
    assert {lane.lock.name: lane.announced(started) for lane in lanes} == {lane.lock.name: lane.changes for lane in lanes}


def test_a_locked_table_gives_nobody_a_row_while_openfga_is_down(tenant: Tenant) -> None:
    """Not even to somebody the lock lets in. The answer says that the catalog cannot judge, not that a grant is missing."""
    cleared, shut_out = Identity.person(CONSUMER_USER), tenant.job
    namespace = f"{tenant.project}$unjudged"
    table = f"{namespace}$t"
    make_namespace(tenant.admin.http, namespace, {cleared.principal: "writer", shut_out.principal: "owner"})
    ok(ask(tenant.admin.http, table, "create"))
    lock = Lock(tenant.admin.http, tenant.project, "unjudged")
    ok(lock.let_in(cleared.principal))
    ok(lock.place(namespace))

    def counts() -> list[int]:
        return [ask(who.http, table, "count_rows").status_code for who in (cleared, shut_out)]

    assert counts() == [200, 403]
    rows = ok(ask(cleared.http, table, "count_rows"))

    with chaos.scaled_to_zero(Workload(kind="deployment", name=chaos.OPENFGA)):
        while_down = [
            answer
            for who in (cleared, shut_out)
            for answer in (ask(who.http, table, "count_rows"), ask(who.http, table, "insert"), credential_for(who.http, table, "read"))
        ]
    _serving()

    assert [(answer.status_code, problem_code(body_of(answer))) for answer in while_down] == [UNAVAILABLE] * 6
    assert counts() == [200, 403]
    assert ok(ask(cleared.http, table, "count_rows")) == rows
