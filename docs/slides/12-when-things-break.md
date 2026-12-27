---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 12 of 13" -->

# When things break

## What each outage does, how it shows, and what to do about it

<!--
For people who run the platform. Assumes deck 5 (a write), deck 10 (the catalog's records) and deck 11 (what is installed).

Answers, times and log lines were captured on 2026-12-27 from the catalog under uvicorn, on real Postgres 19 and a real OpenFGA. The
object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker), and so was the secret store. A small TCP
proxy took each dependency away. The milliseconds show order and overlap on one machine. The seconds come from time-outs in the code.

The drills ran in CI on 2026-12-26 against a whole installation. Their results stand in docs/RESILIENCE.md.
-->

---

# What must still be true afterwards

<div class="cols wide-left">
<div>

<pre><code>history = history_of(self.pipeline, names)<i>1</i>
acknowledged = as_named(
    (c for c in self.commits if c.table in names), author=author)
lost = {run.run_id: … for run in self.unanswered}
landed = {key: p for key, p in history.items()
          if key not in acknowledged
          and p.get("sjobod.run_id") in lost}
…
assert history == acknowledged | landed, …<i>2</i>
assert all(p == lost[p["sjobod.run_id"]]
           for p in landed.values())<i>3</i>
assert [run for run, n in runs.items() if n &gt; 1] == []<i>4</i>
assert Counter(e for e in edges if e not in unowed) \
    == Counter(owed)<i>5</i>
assert Counter(unowed) &lt;= Counter(edges_named(landed)), …</code></pre>

</div>
<div>

<ol class="marks">
<li>What Lance itself holds: every version with its transaction properties.</li>
<li>Every version is one somebody was told about, or one whose answer was lost. None is missing.</li>
<li>A lost answer's commit is whole, or absent.</li>
<li>No run committed twice.</li>
<li>The catalog's provenance names exactly these commits.</li>
</ol>

</div>
</div>

**A refusal costs somebody a retry. A wrong history costs trust in the data.** So the catalog may be unavailable, and each of the six outage drills ends with this comparison and not with "it answers again".

<p class="src">tests/e2e-py/test_the_estate_is_resilient.py · Drills.assert_correct; the names in the loops are shortened</p>

<!--
A drill takes one dependency of a deployed release away, writes meanwhile, and brings it back.

The last line allows one gap. A catalog killed right after a commit may not have recorded that it owes an announcement, so a commit
whose answer was lost may lack its provenance. It may not have a wrong one.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `docs/RESILIENCE.md`
-->

---

# Each dependency, taken away

<table class="plain tight">
<tr><td><strong>away</strong></td><td><strong>an append, port closed</strong></td><td><strong>an append, server silent</strong></td><td><strong>Retry-After</strong></td><td><strong>/readyz</strong></td></tr>
<tr><td>object store</td><td>503 in 0.03 s</td><td>503 in 5.0 s</td><td>5</td><td>503 unhealthy</td></tr>
<tr><td>OpenFGA</td><td>503 in 1.4 s, soon 0.04 s</td><td>503 in 18.0 s</td><td>5</td><td>503 unhealthy</td></tr>
<tr><td>Postgres</td><td>503 in 0.02 s</td><td>503 in 5.0 s, but see below</td><td>5</td><td>200 degraded</td></tr>
<tr><td>the bus</td><td>200, its event is owed</td><td></td><td></td><td>200 degraded</td></tr>
<tr><td>the secret store</td><td>200 while the signing key is held</td><td></td><td></td><td>200 degraded</td></tr>
<tr><td>… and no key held</td><td>503 in 0.01 s</td><td></td><td>15</td><td>503 unhealthy</td></tr>
<tr><td>the token issuer</td><td>200 while its public keys are held</td><td></td><td></td><td>200 ready</td></tr>
<tr><td>… and no keys held</td><td>503 in 0.02 s</td><td></td><td>5</td><td>200 ready</td></tr>
</table>

**Every refusal here is 503, code 17: "I could not ask" must not look like "no".** One case still does. With the issuer away, a token signed with a key the catalog had not seen got 503 at the first try and 401 at the next two.

**A silent Postgres is the worst of them.** A request on a connection the pool already held got no answer in 200 s, when our client gave up. The 503 in 5 s came from the next ones, which had to open a connection.

<p class="src">captured, except the bus's /readyz, which is read from the code; no refused append had landed</p>

<!--
"Silent" is a server that accepts the connection and the bytes and never answers. It is the worse kind, since nothing says that it is
gone.

Postgres, silent: the server's machine still acknowledged what was sent, and the server said nothing. The catalog sets no time-out of its
own on an answer; the 30 seconds for a statement are counted by the server. So only the request's deadline of 300 seconds ends such a
wait. A second capture, with a deadline of 8 seconds, got its 503 after 8.0. The work behind it went on, and held its connection until the
server was back. A machine that disappears is another case: the TCP settings notice that within about a minute. The first request here was
a describe; the append came after it.

The 401 lasts up to 30 seconds. The catalog asks the issuer for an unknown key at most once in that time, and between two tries it judges
by the keys it holds, as if the key did not exist.

The issuer is not among the things /readyz asks about. A catalog that starts while it is away reports ready and answers 503 to
everybody who presents a token of that issuer. The log says oidc_issuer_unusable at the start.

The bus row is from a bus that refuses every publish, and its readiness is read from the code: the bus is reported and not required.
Empty cells were not captured.

In the first three outages GET /management/v1/me still answered 200, without what it could not look up, and /livez answered 200.

Sources: `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `services/catalog/src/catalog/api/signing_gate.py`, `services/catalog/src/catalog/main.py`, `packages/lakehouse/src/lakehouse/database.py`
-->

---

# OpenFGA stops, and comes back

![w:1150](assets/12-openfga-away.svg)

<p class="filename">four lines of the catalog's log, each the first of its name</p>

```text
+0.04 s  WARNING  openfga_call_retry         attempt=1 exception_type=ClientConnectorError
+1.80 s  ERROR    openfga_check_unavailable  relation=can_get_metadata object=table:5ffa6ae1-…
+3.80 s  WARNING  dependency_unavailable     dependency=openfga
+4.81 s  WARNING  openfga_circuit_open       relation=can_get_metadata object=namespace:0a475dc0-…
```

**The circuit answers at once instead of making everybody wait, and it costs a little at the end.** OpenFGA was back at 17.2 s, and the catalog refused until 19.8 s because its 15 s were not over.

<p class="src">captured; seconds since OpenFGA stopped</p>

<!--
Five outages in a row open the circuit. Describe, append and list made three of them. A call to /management/v1/me asks OpenFGA
four things at once, each with one try, and made the rest.

What the callers see in a cluster differs. Once a pod is not ready, the Gateway stops sending to it and answers its own 503.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `packages/lakehouse/src/lakehouse/process/health.py`
-->

---

# Three tries, then a closed door

<div class="cols wide-left">
<div>

<pre><code>circuit = _circuit_of(client)
if circuit.refuses():<i>1</i>
    log.warning("openfga_circuit_open", extra=extra)
    raise ServiceUnavailableError("authorization service unavailable")
try:
    answer = await retrying(retry)(operation)()<i>2</i>
except FAIL_CLOSED as exc:
    if _is_transient(exc):
        circuit.outage()
    else:
        circuit.answered()<i>3</i>
    log.exception(event, extra=extra)
    raise ServiceUnavailableError(…) from exc<i>4</i>
circuit.answered()
return answer</code></pre>

</div>
<div>

<ol class="marks">
<li>Open: nothing is sent.</li>
<li>3 tries. The wait before try <em>n</em>+1 is min(0.2 · 2<sup><em>n</em>−1</sup> + jitter up to 1 s, 2 s). No try starts after 15 s.</li>
<li>A 4xx is an answer, 429 excepted: OpenFGA is there.</li>
<li>No path from here leads to "allowed" or to "denied".</li>
</ol>

</div>
</div>

**One failed try may be no more than a dropped connection, so there are two more.** After that the answer is 503. "Allowed" would open the data to everybody during an outage, and "denied" would tell people that a grant of theirs is gone.

<p class="src">packages/lakehouse/src/lakehouse/governed/fga_resilience.py · guarded, RetryPolicy</p>

<!--
The jitter is tenacity's wait_exponential_jitter with its default of one second at most.

A write that OpenFGA rolled back with 409 is also sent again, and is no outage.

The OpenFGA client library has retries of its own. They are switched off, or the two would multiply.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `packages/lakehouse/src/lakehouse/governed/fga_provision.py`
-->

---

# Five outages open the circuit

![w:1130](assets/12-circuit.svg)

<div class="cols wide-left">
<div>

```python
def refuses(self) -> bool:
    return (self._opened_at is not None and
            time.monotonic() - self._opened_at < BREAKER_RESET_SECONDS)  # 15

def outage(self) -> None:
    self._outages += 1
    if self._opened_at is not None or self._outages >= BREAKER_THRESHOLD:  # 5
        self._opened_at = time.monotonic()
```

</div>
<div>

<p class="filename">captured, OpenFGA accepts and is silent</p>

```text
describe           503 after 17.3 s
insert             503 after 18.0 s
list               503 after 18.0 s
/management/v1/me  200 after  2.1 s
```

</div>
</div>

**A silent OpenFGA is the expensive case:** 3 tries of 5 s each and the waits between them, for every request. The circuit keeps a hundred requests from each doing that. After the 15 s every call is sent again, not one chosen as a probe, and the first to end decides.

<p class="src">packages/lakehouse/src/lakehouse/governed/fga_resilience.py · _Circuit; the line breaks of refuses are ours</p>

<!--
Each process has its own circuit. Sharing it between pods would need something to share it through, and that can be away too.

The time-out of one request to OpenFGA is 5 seconds.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `packages/lakehouse/src/lakehouse/governed/fga_provision.py`
-->

---

# How long anything may take

<table class="plain tight">
<tr><td><strong>waiting for</strong></td><td><strong>at most</strong></td><td><strong>then</strong></td></tr>
<tr><td>a connection to the object store</td><td>2 s</td><td>503</td></tr>
<tr><td>one store request, listing and describing</td><td>5 s, no retry of ours</td><td>503</td></tr>
<tr><td>one store request, moving rows</td><td>120 s, 3 retries</td><td>503</td></tr>
<tr><td>one OpenFGA request</td><td>5 s, 3 tries</td><td>503</td></tr>
<tr><td>a connection from the database pool</td><td>5 s</td><td>503</td></tr>
<tr><td>one SQL statement</td><td>30 s, set in the session</td><td>the statement is cancelled</td></tr>
<tr><td>an overlapping claim of a place</td><td>10 s</td><td>409</td></tr>
<tr><td>one document of the issuer's</td><td>15 s, to the last byte</td><td>503</td></tr>
<tr><td><strong>the request, everything together</strong></td><td><strong>300 s</strong></td><td>503 or 500, next slide</td></tr>
<tr><td>a pod that is stopping</td><td>315 s = 5 + 300 + 10</td><td>SIGKILL</td></tr>
</table>

**Each wait has its own limit, and the request has one above them all.** Retries multiply: Lance itself lists a table's versions up to 6 times per open, so the catalog adds none for metadata. The request's limit is for all that nobody thought of, such as the silent Postgres above.

<p class="src">catalog/core/config.py; fga_resilience.py; database.py; oidc.py; row_locks.py; chart/values.yaml</p>

<!--
The render of the chart ties the last two together: a pod's grace period is the preStop sleep, the request deadline and ten seconds of
teardown. Raising catalog.requestDeadlineSeconds raises the grace period with it.

The issuer has two documents, its configuration and its key set. A request waits for both only where the catalog holds no keys yet.

The deadline is a wall clock around the door. It is not passed on to S3 or to OpenFGA as a remaining budget; the limits above bound
those calls. Opening a table on a silent store is reckoned at 33 seconds by a comment in config.py; the doors captured here gave up at 5.
What is passed on is one bit, whether the request has already been answered, and the next two slides show who reads it.

Sources: `services/catalog/src/catalog/core/config.py`, `packages/lakehouse/src/lakehouse/governed/oidc.py`, `services/catalog/src/catalog/services/row_locks.py`, `chart/templates/_helpers.tpl`
-->

---

# The deadline answers the caller, and closes the commit

<div class="cols wide-left">
<div>

<pre><code>door = asyncio.create_task(serve())
try:
    await asyncio.wait_for(asyncio.shield(door),<i>1</i>
                           timeout=self._seconds)
    return
except TimeoutError: …
commit_begun = mark.settle()<i>2</i>         # _answer_late
if commit_begun:
    await _answer_outcome_unknown(…)          # 500
else:
    await _answer_unavailable(send, …)        # 503

# process/request_commits.py
class CommitMark:
    def begin(self):
        with self._lock:
            if self._closed:
                raise LateCommitRefusedError(…)<i>3</i>
            self._begun = True</code></pre>

</div>
<div>

<ol class="marks">
<li>The work is shielded: it goes on after the answer, so it can release what it holds.</li>
<li>Under one lock: had a commit to the database begun? If not, none may begin now.</li>
<li>A transaction that makes the change calls <code>begin()</code> just before it commits.</li>
</ol>

<p class="filename">captured, deadline set to 3 s</p>

```text
503 Service Unavailable, code 17
the request did not finish within 3 s
and runs on; its outcome is unknown,
so read what it changes before
retrying it
```

</div>
</div>

**Cancelling the work was the obvious way, and is not what happens.** A thread in the middle of a commit cannot be cancelled, and a cancelled task would leave its locks and unfinished steps to others. So the work runs on, and only its commit to the database is refused. The caller hears at once that the outcome is open.

<p class="src">packages/lakehouse/…/service_app/deadline.py · RequestDeadlineMiddleware; process/request_commits.py · CommitMark</p>

<!--
The two pieces of code are from two files. The 500 is read from the code and was not captured.

An answer that has begun, such as a download, has no deadline: its status line is already sent.

What the mark does not cover: a Lance commit in the object store, and a write to OpenFGA. Both can still land after the 503, which is
why the text tells the caller to look first. Bookkeeping around a change, such as a commit turn or the row of an Idempotency-Key, is
written in another kind of transaction (`filing` and not `writing`), which is not counted either.

Sources: `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `packages/lakehouse/src/lakehouse/process/request_commits.py`
-->

---

# A 503 whose commit had landed

![w:1080](assets/12-late-write.svg)

```text
ERROR    request_deadline_passed             seconds=3.0 commit_begun=False
WARNING  event_not_owed                      LateCommitRefusedError: the request was answered at its …
INFO     request_past_its_deadline_finished  POST /v1/table/research$bronze$recordings/insert
```

**The row is in the table: `count_rows` said 3, at version 2.** Its provenance row and its event are not, because they would have been written after the answer. The reconciler announces such a version later if its author was recorded (deck 5). A client that sends an `Idempotency-Key` can simply ask again.

<p class="src">captured: another session held a lock on sjobod.provenance; the deadline was 3 s instead of 300</p>

<!--
The deadline had to be short to show this. With the default of 300 seconds the same lock ended otherwise: Postgres gave the statement up
after 30 seconds, and the caller got 200 with version 2, after 30.1 seconds. The event and the provenance row were missing there too, and
the log said event_not_owed.

commit_begun is about the catalog's database and nothing else. Here it reads False although version 2 was in the table, so nobody should
take that line of the log to mean that nothing was written. The answer says "unknown" in both cases.

Without the short deadline the same insert waited 30 seconds, for the statement time-out, and then answered 200 with version 2. The log
had event_not_owed there too. The bookkeeping after a commit never turns a commit that landed into an error.

Sources: `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# The gates before a door

<div class="cols">
<div>

<table class="plain tight">
<tr><td><strong>in this order</strong></td><td><strong>refuses</strong></td><td><strong>with</strong></td></tr>
<tr><td>request deadline</td><td>after 300 s</td><td>503, 500</td></tr>
<tr><td>write limit</td><td>a 9th bulk write, or more than 512 MiB of them</td><td>429</td></tr>
<tr><td>body limit</td><td>over 256 MiB of rows, or 8 MiB of anything else</td><td>413</td></tr>
<tr><td>signing gate</td><td>a write, with no key to sign its event</td><td>503</td></tr>
<tr><td>read-only window</td><td>a write</td><td>503</td></tr>
<tr><td>authentication</td><td>no token, or a bad one</td><td>401</td></tr>
<tr><td>the door</td><td colspan="2">reads the body only now</td></tr>
</table>

</div>
<div>

<p class="filename">9 MiB of JSON to describe, 0.02 s</p>

```text
413 Payload Too Large
request body exceeds the 8388608-byte limit
of this route; write large payloads directly
to object storage with vended credentials
instead of through the catalog
```

<p class="filename">a create in the read-only window, 0.002 s</p>

```text
503 MaintenanceMode        Retry-After: 60
Catalog is in read-only maintenance mode;
retry after the window.
```

</div>
</div>

**The cheap questions come first, and the token is checked before a byte of the body is buffered.** Otherwise anybody without an account could fill the catalog's memory with uploads.

<p class="src">packages/lakehouse/…/service_app/factory.py · build_service_app; services/catalog/…/main.py; both answers captured</p>

<!--
The numbers are per pod and the chart's defaults. The write limit is the outer of the two size gates, but it counts a write only from
the first read of its body, which comes after authentication. So a slow upload without a valid token takes no place.

Thin layers are left out: the ones that read the path, refuse an escaped slash in it, forbid caching, open the trace, catch a panic of a
native library, and turn a store outage into 503. A deployment with rows pods also passes row doors on to them, outside the deadline and the write limit, since those pods hold
the request to their own.

Sources: `packages/lakehouse/src/lakehouse/service_app/factory.py`, `services/catalog/src/catalog/main.py`, `services/catalog/src/catalog/api/maintenance_mode.py`
-->

---

# Saying no under load

<div class="cols wide-left">
<div>

<pre><code>hold = WriteHold(self._load)
arrived = 0

async def counted_receive():
    nonlocal arrived
    try:
        if not hold.begun:
            hold.begin(declared or 0)<i>1</i>
        message = await receive()
        if declared is None:
            arrived += len(message.get("body", b""))
            hold.reach(arrived)<i>2</i>
    except ThrottlingError:
        await refusal.refuse()<i>3</i>
    return message</code></pre>

</div>
<div>

<ol class="marks">
<li>Counted at the first read of the body: one more write, and its declared length.</li>
<li>No length declared: counted as it arrives.</li>
<li>Refused in the middle of an upload, if need be.</li>
</ol>

<p class="filename">captured, the limit set to 1 write</p>

```text
slow append      200 after 2.09 s
second append    429 after 0.003 s
                 Retry-After: 1, code 21
count_rows       200 meanwhile
second, again    200 once the first ended
```

</div>
</div>

**Rows in a request pass through memory, so their number is bounded and there is no queue.** A queue would hold the bodies it is meant to keep out. The limit stays below the number of request threads, or writers could fill them and no read would find one: the settings refuse such a pair at the start.

<p class="src">services/catalog/src/catalog/api/load_shed.py · WriteConcurrencyLimitMiddleware; core/config.py</p>

<!--
Large data goes past this limit altogether: a client writes its files to the store with vended credentials and sends the catalog only a
manifest (deck 4).

In a recorded load run on 2026-12-19, 16 workers for ten minutes on one pod, no write was refused like this and 85 pages of the commit
feed were. The feed has two seats of its own per pod.

CatalogWritesShedSustained warns after 15 minutes. The remedy is more rows pods, or a higher limit together with more memory.

Sources: `services/catalog/src/catalog/api/load_shed.py`, `services/catalog/src/catalog/core/config.py`, `docs/load/2026-12-19-mixed.md`
-->

---

# Two questions the kubelet asks

<div class="cols">
<div>

<pre><code>def answering(self, name):
    answer = self._answers[name]
    if not answer.answering \
       or answer.answered_at is None:
        return False
    return self._clock() - answer.answered_at \
        &lt;= 2 * (self._interval + self._budget)<i>1</i>
…
down = [d for d in self._dependencies
        if not self.answering(d.name)]
if any(d.required for d in down):<i>2</i>
    return Readiness(
        status=ReadinessStatus.unhealthy, …) # 503
return Readiness(status=ReadinessStatus.degraded
    if down else ReadinessStatus.ready, …)   # 200</code></pre>

</div>
<div>

```yaml
readinessProbe:
  httpGet: { path: /readyz, port: probes }
  initialDelaySeconds: 5
  periodSeconds: 10
livenessProbe:
  httpGet: { path: /livez, port: probes }
  initialDelaySeconds: 10
  periodSeconds: 20
  timeoutSeconds: 3
  failureThreshold: 3
```

<p class="filename">/readyz with OpenFGA stopped: 503</p>

```json
{"status": "unhealthy", "components": {
  "store": "healthy", "openfga": "unavailable",
  "database": "healthy", "bus": "healthy", …}}
```

</div>
</div>

<ol class="marks">
<li>20 s: a blocked event loop reads nothing, and its last good answer must not stand.</li>
<li>Only the object store and OpenFGA are required. A missing signing key makes a pod unready too.</li>
</ol>

**`/livez` names no dependency, because a restart brings none of them back.** `/readyz` reads the last result of a background check, so a slow dependency cannot hold up the probe.

<p class="src">packages/lakehouse/…/process/health.py · HealthWatch; chart/templates/_helpers.tpl · lance.appProbes</p>

<!--
Each dependency is read every 5 seconds, within 5 seconds.

Postgres is reported and not required: a door that needs it answers for itself, and those that do not go on.

The probes have a port and a thread of their own. On the serving port a burst of requests would hold a probe past its time-out, and
a busy pod would be restarted for being busy.

Sources: `packages/lakehouse/src/lakehouse/process/health.py`, `packages/lakehouse/src/lakehouse/process/probes.py`, `chart/templates/_helpers.tpl`, `docs/adr/0203-a-lakehouse-process-tells-the-truth-about-itself.md`
-->

---

# How soon a pod knows

![w:1130](assets/12-noticed.svg)

<p class="filename">the two lines that frame an outage</p>

```text
WARNING  dependency_unavailable  dependency=store  error=OSError: … Could not connect to server
INFO     dependency_answering    dependency=store
```

**Between 4 and 8 seconds, and 2 to 5 to see that it is over.** One line at each change, and not one for every failed read, so the log of a long outage stays readable. The gauge `dependency_answering` holds the same fact for each pod.

<p class="src">captured: from the moment the proxy closed or fell silent to the first /readyz that said so</p>

<!--
The loop reads every 5 seconds with a budget of 5, so about 10 seconds is the longest it should take.

The kubelet adds its own time. It asks every 10 seconds, and the chart sets no failure threshold for readiness, so Kubernetes' default
of three failures applies before the pod stops getting requests. Until then callers get the catalog's own 503.

One run of each case, so these are examples and not averages.

Sources: `packages/lakehouse/src/lakehouse/process/health.py`, `chart/templates/_helpers.tpl`
-->

---

# SIGTERM with an upload in flight

![w:1150](assets/12-drain.svg)

**The request that was there is finished, and a new one is not taken.** The flag for `/readyz` is set in the signal handler itself. uvicorn runs an app's own shutdown code only after the last request is done, and a flag set there would say "ready" through the whole drain.

In a cluster the pod first sleeps for 5 s (`lifecycle.preStopSeconds`), so that the Gateway has stopped sending before the port closes. Then requests have the 300 s of their deadline, and 10 s are kept for teardown: `terminationGracePeriodSeconds: 315`.

<p class="src">captured: uvicorn with the chart's arguments, probes on a port of their own; process/draining.py · arm_drain_on_sigterm</p>

<!--
The process logged drain_armed_by_sigterm at the signal. The append was 100 rows sent in pieces over 4.8 seconds, and it answered 200
with version 2.

The preStop sleep was not part of the capture. Its order matters: a port that closes at once gives connection errors to clients whom
the Gateway still sends there.

Maintenance has another grace period, 120 seconds. A pass that does not end in that time is taken up again by another replica (deck 8).

Sources: `packages/lakehouse/src/lakehouse/process/draining.py`, `chart/templates/services.yaml`, `chart/values.yaml`
-->

---

# A loop that ends takes its process along

<div class="cols wide-left">
<div>

<pre><code>def _ended(self, task):
    name, kept = self._running.pop(task)
    if self._winding_down or task.cancelled():<i>1</i>
        return
    cause = task.exception()
    if cause is None and not kept:<i>2</i>
        return
    self._end("background_work_ended", loop=name, cause=cause)

def end_process(event, *, code=EX_SOFTWARE, …):
    log.critical(event, extra=extra, exc_info=cause)
    flush_telemetry(flush_seconds)<i>3</i>
    os._exit(code)<i>4</i></code></pre>

</div>
<div>

<ol class="marks">
<li>Stopped on purpose.</li>
<li>A task may finish. A loop may not, not even without an error.</li>
<li>3 s at most, or the last line would never leave the pod.</li>
<li>70. <code>sys.exit</code> would wait for every thread, and one that never returns would keep the pod up.</li>
</ol>

<p class="filename">captured, with a loop written to fail</p>

```text
CRITICAL background_work_ended
         loop=catalog-events-relay
exit code 70
```

</div>
</div>

**A pod that answers while half its work has stopped is the kind nobody notices.** Restarting the loop inside the process was the alternative: the same broken state would stay in memory, and an error that comes back each time would show nowhere but in a log. An error inside one request does not do this; it is a 500.

<p class="src">packages/lakehouse/src/lakehouse/process/supervision.py · Supervisor._ended, end_process</p>

<!--
A tick of a timer that raises is not the end of its loop either. It is logged, counted as failed, and tried in the next window (deck 10).

A panic inside a native library is no ordinary exception. In a background loop it ends the process, too.

Sources: `packages/lakehouse/src/lakehouse/process/supervision.py`, `docs/adr/0203-a-lakehouse-process-tells-the-truth-about-itself.md`
-->

---

# The secret store, and a key that is held

![w:1150](assets/12-signing.svg)

<div class="cols">
<div>

<p class="filename">a create with no signing key</p>

```text
503 SigningUnavailable     Retry-After: 15
The catalog cannot sign the announcement this
write would make; retry once its signing key
is back.
```

</div>
<div>

<p class="filename">/readyz, the same moment; its second half was wrong</p>

```text
"signing": "the secret store did not answer
the read of the signing key, and this process
holds no login it admitted"
```

</div>
</div>

**The write is refused before the commit, because its readers would refuse an unsigned event.** Reads went on throughout. A key once read is kept while the login to the secret store may be used, 13.5 of its 15 minutes at the defaults, so a short outage passes unseen.

<p class="src">captured with a stand-in secret store; api/signing_gate.py · unsigned_refusal; lakehouse/governed/signing_key.py</p>

<!--
In the first 1.8 seconds only the two secrets of the signing key failed; the login was admitted, and secret-store stood as healthy in the
same answer. The sentence about the login is a fixed one: the catalog says it for every unanswered read of a key it does not hold yet. So
trust the first half, and look at the store's own log for the rest.

The catalog logs in again when half of the lease is used, so when the store goes away between 6 and 13.5 minutes of use are left. The key
goes at the first re-read after that, which can be 5 minutes later.

A catalog that cannot log in at all does
not start: it tries for about two minutes and exits.

The key is read again every 300 seconds, and every 15 while it is missing.

The drill in CI shortens the login to two minutes, seals the store, sees writes accepted, then refused with this 503, and accepted
again afterwards.

The issuer works alike. The catalog fetches its public keys every 5 minutes and keeps the last good ones, so tokens go on being
accepted. A token signed with a key it has not seen gets 503 when the catalog asks the issuer and fails, and 401 for the rest of 30
seconds, since it asks at most once in that time.

Sources: `services/catalog/src/catalog/api/signing_gate.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/secrets.py`
-->

---

# The catalog, killed among four writers

![w:1100](assets/12-kill.svg)

<table class="plain tight">
<tr><td><strong>the kill came</strong></td><td><strong>the writer sees</strong></td><td><strong>the table has</strong></td><td><strong>its event</strong></td></tr>
<tr><td>before the manifest</td><td>no answer</td><td>nothing of it; unused files, removed by maintenance</td><td>none, rightly</td></tr>
<tr><td>after the manifest</td><td>no answer</td><td>the version, whole</td><td>from the reconciler, if an author was recorded</td></tr>
<tr><td>after the answer</td><td>"version 7"</td><td>version 7</td><td>a row that the relay sends</td></tr>
</table>

**A writer without an answer looks before it tries again.** pylance says so itself: "the commit may or may not have been applied". The drill fails when none of its kills cost anybody an answer, because it would then have tested the easy case only.

<p class="src">tests/e2e-py/test_the_estate_is_resilient.py · test_a_catalog_killed_mid_commit_…</p>

<!--
SIGKILL goes to uvicorn in every catalog pod at once, so no other pod can answer meanwhile. The four writers commit through
version/create with stock pylance.

How to look: the new version's transaction names the run that made it. For the row doors an Idempotency-Key does the looking.

The case in the second row with no author: an insert without an Idempotency-Key, cut short right after the commit. The version stands, is
counted as unauthored, and is not announced. CatalogCommitsUnauthored is critical for that reason.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `tests/e2e-py/chaos.py`, `docs/RESILIENCE.md`
-->

---

# Six drills, on a whole installation

![w:1130](assets/12-drills.svg)

**All six ended with the comparison holding.** The bars are the length of the whole drill, outage included, and not a time to recover: the bus was kept away for 70 s so that a client's reconnecting would run out, and the secret store's drill waits for a login of two minutes to end.

While the bus was away, two commits and a grant were accepted, and all three were announced afterwards. **No drill takes Postgres away.** What this deck says about it comes from the captures and the runbook.

<p class="src">docs/RESILIENCE.md, CI on 2026-12-26; run them with pytest --chaos against a release you may break</p>

<!--
The store's drill also checks how long a refusal may take: 60 seconds at the defaults, worked out from the time-outs, for the worst path
through Lance's six listings.

The installation in CI uses development versions of the store, the bus and the rest, with one replica of most.

Another lane, make e2e-cas, asks whether a store may be trusted with commits at all: eight threads create one object, and exactly one
may win. Run it against your own store before you use it.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`, `tests/e2e-py/test_object_store_cas_e2e.py`
-->

---

# Four of the 73 alerts

```yaml
- alert: CatalogEventsOwedAging                                                     # critical, for 5m
  expr: max(catalog_events_owed_oldest_age_seconds) > 300
- alert: CatalogDatabasePoolExhausted                                               # critical, for 10m
  expr: sum(increase(db_client_connection_timeouts_total{service_name=~"catalog|catalog-rows"}[5m])) > 0
- alert: CatalogCommitsUnauthored                                                   # critical
  expr: sum(increase(catalog_commit_reconcile_unauthored_total[15m])) > 0
- alert: LakehouseTimerStopped                                                      # warning, for 2m
  expr: ((time() - max by (timer) (timer_last_claimed_seconds)) > 3 * max by (timer) (timer_period_seconds))
        unless on (timer) (sum by (timer) (increase(timer_turns_total{outcome="held"}[30m])) > 0)  or …
```

<table class="plain tight">
<tr><td><strong>it means</strong></td><td><strong>look at</strong></td><td><strong>do</strong></td></tr>
<tr><td>a change nobody has been told of</td><td><code>events_relay_publish_failed</code></td><td>bring the bus back; the relay sends the rest</td></tr>
<tr><td>requests get no connection in 5 s</td><td><code>pg_stat_activity</code>: who holds them, and since when</td><td>end that session, then consider <code>pool.size</code></td></tr>
<tr><td>a version no door recorded</td><td><code>commit_unauthored</code>: table and version</td><td>find out which credential wrote it</td></tr>
<tr><td>a timer runs on no replica</td><td><code>timer_claim_unread</code></td><td>usually the database; held in a read-only window</td></tr>
</table>

**An alert is about what somebody would miss, and 17 of the 73 are critical.** 46 name their page in the runbook. Sjöbod ships the rules as a file, and the platform's own alerting evaluates them.

<p class="src">deploy/alerting/rules.yml, the remarks are ours; proven with made-up series in rules_test.yml</p>

<!--
The second arm of LakehouseTimerStopped, after "or", catches a timer that can only ever say "unread". It is left out here.

rules_test.yml feeds each rule a series and says when it must fire: CatalogEventsOwedAging is quiet at 10 minutes and fires at 11 for an
age that grows by a minute each minute.

Shedding (CatalogWritesShedSustained) and a 5xx ratio over 5 % (HttpServerErrorRatioHigh, critical) are two more to know.

Sources: `deploy/alerting/rules.yml`, `deploy/alerting/rules_test.yml`, `docs/runbooks/RUNBOOK-oncall.md`
-->

---

# An alert at night, with 25 minutes to spare

![w:1130](assets/12-credential.svg)

<div class="cols">
<div>

```bash
# 1  Which refresh failed, and why?
kubectl describe externalsecret sjobod-database-catalog
# 2  Does the login in use still live?
#    SELECT rolname, rolvaliduntil FROM pg_roles
# 3  Mend the cause, then do not wait for the timer:
kubectl annotate externalsecret sjobod-database-catalog \
  force-sync=$(date +%s) --overwrite
```

</div>
<div>

```yaml
expr: >-
  (time() - min by (service_name, …)
     (database_credential_issued_seconds))
  > 2 * max by (service_name, …)
     (database_credential_refresh_seconds)
for: 5m
```

</div>
</div>

**The alert is about the renewal, so it comes before anybody is refused.** Restarting the catalog would not help: a new pod reads the same old login. If nobody acts, `/readyz` turns to `degraded` and the doors that need the database answer 503. They recover by themselves with the next login.

<p class="src">docs/runbooks/RUNBOOK-oncall.md · The catalog's database unavailable or its pool exhausted; times at the chart's defaults</p>

<!--
A worked example from the runbook, not an incident that happened. The usual causes are named there: the secret store unreachable, its
role or policy refused, or its database engine not issuing.

If ESO did renew the login and a pod still reports the old one, the kubelet has stopped updating that pod's files. Then a new pod does
help.

Two missed refreshes are 30 minutes, and five more make sure that it is no delay. The login then has 25 left.

The log line to expect once it is too late is dependency_unavailable with dependency=database. Its error says why.

Sources: `docs/runbooks/RUNBOOK-oncall.md`, `deploy/alerting/rules.yml`, `chart/values.yaml`
-->

---

# From a backup, and what cannot come back

<div class="cols">
<div>

<ol class="marks">
<li><code>readOnlyWindow: true</code> in git. Writes answer 503, timers and maintenance hold. Wait 900 s for the vended credentials.</li>
<li>Postgres: the roles as the platform provisions them, then OpenFGA's dump, then the catalog's, each in one transaction.</li>
<li>Every bucket from the same point, then compared by key, size and SHA-256.</li>
<li>Each database ExternalSecret synced at once: the old logins belong to the old server.</li>
<li>The store's event configuration, so that maintenance hears of new objects.</li>
<li><code>readOnlyWindow: false</code>. Every pod starts anew.</li>
</ol>

</div>
<div>

<table class="plain tight">
<tr><td><strong>case</strong></td><td><strong>what is gone</strong></td></tr>
<tr><td>an unkeyed insert, cut short after its commit</td><td>its event; the version stands and is counted</td></tr>
<tr><td>a maintenance report, unsigned or unstored</td><td>the report; counted</td></tr>
<tr><td>a pod killed outright</td><td>telemetry still in its memory</td></tr>
<tr><td>the bus rebuilt empty</td><td>the log of announcements; events still owed are sent</td></tr>
<tr><td>the store older than the databases</td><td>rows name files that are gone: refuse it</td></tr>
<tr><td>the store newer</td><td>who made the newest versions, for good</td></tr>
</table>

</div>
</div>

**The reconcilers do not repair a restore.** They finish steps and announce commits whose author a row names. A version without that row stays unauthored. So the order of the two copies matters less than their moment: both from inside one window.

<p class="src">docs/runbooks/RUNBOOK-restore.md · Restore; docs/RESILIENCE.md · Where it can bite</p>

<!--
The 900 s are vending.ttlSeconds. Where the store's shortest session is longer, wait for that one.

What is proven: make backup-restore builds an estate, dumps it, replaces both stores with empty ones, restores, and compares every
record, every access answer and every provenance row.

What is not: a point-in-time restore of Postgres and a snapshot of the store are written down and never drilled. No target is stated for
how long a restore takes or how much may be lost. Measure both on your own platform.

The secret store and telemetry are not in this backup either; the platform keeps them.

Sources: `docs/runbooks/RUNBOOK-restore.md`, `docs/RESILIENCE.md`, `docs/DURABILITY.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
