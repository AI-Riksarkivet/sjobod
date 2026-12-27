---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 6 of 13" -->

# Who may do what

## A verified name, a stored grant, one question per request

<!--
Assumes deck 1: a project owns a warehouse, a warehouse holds namespaces and tables, and every request goes through the
catalog.

Tokens, requests, answers, tuples, audit records and call traces were captured on 2026-12-27 from the catalog running on real Postgres
19 and a real OpenFGA 1.23.1. The object store, its credential service and the bus were the test suite's stand-ins. The milliseconds
show order and overlap on one machine. They are not production latencies.

Code and model lines on the slides are the repository's, shortened where … stands. A uuid is cut after its first eight characters.
-->

---

# Four questions, and who answers each

<table class="plain">
<tr><td><strong>question</strong></td><td><strong>answered by</strong></td><td><strong>no</strong></td><td><strong>no answer</strong></td></tr>
<tr><td>Who is calling?</td><td>the catalog itself, from the token's signature and claims</td><td>401</td><td>503: no key set to judge with</td></tr>
<tr><td>Which right does this door ask?</td><td>a table in <code>rungs.py</code>: <code>insert</code> asks <code>can_write_data</code></td><td></td><td>500: a door the table lacks admits nobody</td></tr>
<tr><td>Which object is this name?</td><td><code>__manifest</code> and the object's row, which holds its uuid</td><td>the same 403 or 404 as a hidden one</td><td>503</td></tr>
<tr><td>Does the caller hold the right on it?</td><td>OpenFGA, from stored grants and the model</td><td>403 or 404</td><td>503: silence is never a yes</td></tr>
</table>

**The grant is on the uuid.** A rename keeps it, and a new table under an old name has none of the old one's.

**No service is trusted for where it runs.** A pod in the same cluster, the maintenance worker and the console's user all bring a token, and all are asked the same four questions.

<p class="src">services/catalog/src/catalog/api/authz/rungs.py · action_relation, undeclared_door</p>

<!--
The probes and the metrics are outside this; so are the few routes that need a caller and no grant, such as /management/v1/me, which
answers only about the caller.

Sources: `services/catalog/src/catalog/api/authz/rungs.py`, `services/catalog/src/catalog/api/authz/route_guard.py`, `services/catalog/src/catalog/api/authz/decisions.py`
-->

---

# What a token says, and what is read of it

<div class="cols wide-left">
<div>

<pre><code>{ "alg": "RS256", "kid": "test-loopback-key", … }<i>1</i>
.
{ "iss": "http://127.0.0.1:39895",<i>2</i>
  "aud": "lance-catalog",<i>3</i>
  "iat": 1798369472,
  "exp": 1798370072,<i>4</i>
  "sub": "CgNib2ISBWxvY2Fs",<i>5</i>
  "email": "bob@example.com",
  "email_verified": true,
  "federated_claims": {
    "connector_id": "local",
    "user_id": "bob" } }<i>6</i>
.
signature<i>1</i></code></pre>

</div>
<div>

<ol class="marks">
<li>Checked against the key <code>kid</code> names, in the issuer's published key set.</li>
<li>Must be an issuer this deployment names. It also picks the key set.</li>
<li>Must name this catalog. A token for another application is refused.</li>
<li>Both times are checked, with 60 s for clocks that differ.</li>
<li>Dex packs the user and the connector here: <code>bob</code> + <code>local</code>, in base64.</li>
<li>Read for the name, where a deployment maps Dex connectors.</li>
</ol>

</div>
</div>

**No claim says what Bob may do.** Groups and scopes in a token would be as old as the token. A right is asked of OpenFGA on each request, so a revoke does not wait for `exp`.

<p class="src">packages/lakehouse/src/lakehouse/governed/oidc.py · auth_lifespan.py · CLOCK_SKEW_SECONDS</p>

<!--
A captured token of the test suite's Dex stand-in, decoded. Its email is not used as an identity: an address can be given to somebody
else later.

The issuer here is plain http on loopback, which the test allows. A deployment refuses an issuer that is not https unless
SJOBOD_OIDC_ALLOW_INSECURE is set.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/auth_lifespan.py`, `packages/lakehouse/src/lakehouse/governed/idp_identity.py`, `packages/lakehouse/src/lakehouse/governed/settings.py`
-->

---

# The check, in one function

<div class="cols wide-left">
<div>

<pre><code>def verify(self, token):
    provider = self._provider_for(token)<i>1</i>
    signing_key = self._signing_key_for(provider, token)<i>2</i>
    try:
        payload = jwt.decode(
            token,
            signing_key,<i>3</i>
            algorithms=provider.algorithms,<i>4</i>
            audience=self._audience,
            issuer=provider.spec.issuer,
            leeway=self._leeway,
            options={
                "require": ["exp", "iat", "aud", "sub"],<i>5</i>
                "verify_exp": True, …
            },
        )
        return IDToken.model_validate(payload)
    except (jwt.PyJWTError, ValidationError) as exc:
        raise RefusedTokenError(fault=…) from exc<i>6</i></code></pre>

</div>
<div>

<ol class="marks">
<li>By the claimed <code>iss</code>. An issuer nobody configured is refused without a request to it.</li>
<li>From memory. The issuer is asked only for a <code>kid</code> the held set lacks, or while no set is held.</li>
<li>The key object, which carries its own algorithm. A header that names another is refused.</li>
<li>RSA and ECDSA only: never <code>none</code>, never a shared secret (HS256).</li>
<li>A token with no end is refused, not read as endless.</li>
<li>The fault is kept for the audit record, not told to the caller.</li>
</ol>

</div>
</div>

**Why not ask the issuer about each token?** That is one more request on every call, and an issuer that is down would close the catalog. The price is that a token cannot be called back before its `exp`.

<p class="src">packages/lakehouse/src/lakehouse/governed/oidc.py · OIDCVerifier.verify</p>

<!--
Mark 3 closes a known attack: sign a token with HS256 and use the issuer's public key as the shared secret. PyJWT compares the header's
algorithm with the key's own when it is handed the PyJWK.

The algorithms are the ones both sides know: what the issuer's discovery document lists, among RS256/384/512 and ES256/384/512.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`
-->

---

# Nine refused calls, and what each is told

<table class="plain tight">
<tr><td><strong>the token sent</strong></td><td><strong>what the caller reads</strong></td><td><strong>reason in the audit record</strong></td></tr>
<tr><td>none</td><td>401 Missing bearer token</td><td><code>missing_token</code></td></tr>
<tr><td>ended an hour ago</td><td>401 Invalid or expired token</td><td><code>expired</code></td></tr>
<tr><td>issued an hour from now</td><td>401 Invalid or expired token</td><td><code>not_yet_valid</code></td></tr>
<tr><td>for another application</td><td>401 Invalid or expired token</td><td><code>wrong_audience</code></td></tr>
<tr><td>last eight characters changed</td><td>401 Invalid or expired token</td><td><code>bad_signature</code></td></tr>
<tr><td>HS256, under the issuer's own <code>kid</code></td><td>401 Invalid or expired token</td><td><code>bad_signature</code></td></tr>
<tr><td>a <code>kid</code> nobody published</td><td>401 Invalid or expired token</td><td><code>unknown_key</code></td></tr>
<tr><td>without <code>exp</code></td><td>401 Invalid or expired token</td><td><code>malformed</code></td></tr>
<tr><td>from an issuer nobody configured</td><td>401 Unrecognized token issuer</td><td><code>unknown_issuer</code></td></tr>
</table>

**A token from a known issuer gets one answer, whichever check failed.** Whoever is trying forged tokens would otherwise learn how far they got. The operator reads the reason in the audit record and counts it there.

<p class="src">captured: POST /v1/table/research$bronze$recordings/describe, one request per row · oidc.py · TokenFault</p>

<!--
An issuer whose keys the catalog never got is another case: 503, since the token may be good.

One sentence tells more on purpose. A Dex token without federated_claims, where the deployment maps connectors, answers "The token names
no connector: a client asks for the federated:id scope", because its sender is a developer with a wrong client, not an attacker with a
wrong key: the signature has passed by then.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/door_caller.py`, `packages/lakehouse/src/lakehouse/governed/idp_identity.py`
-->

---

# The issuer changes its key

![w:1150](assets/06-key-set.svg)

<div class="cols">
<div>

**One request fetches the new key.** The first token signed with key 2 finds no match, fetches the set and passes. Others that arrive meanwhile wait for that fetch. One that has waited 1 s is answered 503.

</div>
<div>

**Made-up key ids cannot flood the issuer.** One such fetch per issuer every 30 s. In between, an unknown `kid` is refused from the set in memory. A fetch that fails leaves the old keys in place.

</div>
</div>

<p class="src">an example on a time axis; the periods are KEYS_REFRESH_SECONDS = 300 and UNKNOWN_KID_REFRESH_INTERVAL_SECONDS = 30</p>

<!--
The set is replaced whole. Whether key 1 stays is the issuer's choice: it should publish the old key for as long as tokens signed with it
live.

Two fetches can overlap. The one that began last wins, whichever lands last, so a slow fetch from before the change cannot bring the old
set back (OIDCVerifier._install).

The keys are fetched at start-up too. A pod whose issuer is down starts anyway and answers 503 to that issuer's callers until a fetch
succeeds.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/auth_lifespan.py`
-->

---

# A name that two issuers cannot share

<div class="cols wide-left">
<div>

<table class="plain tight">
<tr><td><strong>who signed in</strong></td><td><strong>principal</strong></td></tr>
<tr><td>Bob, through Dex connector <code>local</code></td><td><code>dex~bob</code></td></tr>
<tr><td>the client <code>audio-pipeline</code>, as itself</td><td><code>dex-client~audio-pipeline</code></td></tr>
<tr><td>the maintenance pod</td><td><code>kubernetes~system:serviceaccount:<br>lakehouse:sjobod-sa-maintenance</code></td></tr>
</table>

```python
@property
def fga_user(self) -> str:
    return f"user:{quote(self.key, safe='')}"
```

`user:kubernetes~system%3Aserviceaccount%3A…` is how the pod is stored. OpenFGA reads `#` in a user as "the members of", so an unescaped subject such as `x#y` could name a group.

</div>
<div>

**`<idp id>~<subject>`.** The deployment gives each issuer its id, and refuses at start-up to give two issuers the same one.

**`-client` and `kubernetes` are machines.** No person's issuer may have such an id. Machines own nothing they create and cannot administer a project's grants by having made something in it.

**Checked for a pod's token only:** it may not have been minted for longer than 1 hour. A token checked offline outlives its pod, and this bounds by how much.

</div>
</div>

<p class="src">packages/lakehouse/src/lakehouse/governed/principal.py · machine_identity.py · idp_identity.py</p>

<!--
Naming a person by the bare sub would do with one issuer. ADR 0208 lets several issuers sign people in, and then two people could have
the same sub.

A Dex that brokers several providers names a person by connector and user id, so renaming a connector is one line in the map and every
grant stays.

The key may be 512 bytes at most as an OpenFGA user, OpenFGA's own limit. A longer one is refused at sign-in, not at the first check.

Sources: `packages/lakehouse/src/lakehouse/governed/principal.py`, `packages/lakehouse/src/lakehouse/governed/machine_identity.py`, `packages/lakehouse/src/lakehouse/governed/idp_identity.py`, `packages/lakehouse/src/lakehouse/governed/settings.py`, `docs/adr/0208-a-person-is-named-by-their-issuer-and-subject-at-any-openid-provider.md`
-->

---

# The model: a table's rights are derived

<div class="cols wide-left">
<div>

<pre><code>type table
  relations
    define parent: [namespace]<i>1</i>

    define writer: [user, role#assignee,<i>2</i>
                    user with non_expired_grant, …]
    define writer_effective: writer or modifier or owner
                    or writer_effective from parent<i>3</i>
    define reader_effective: reader or writer or modifier
                    or owner or reader_effective from parent
    …
    define can_get_metadata: describer_effective
    define can_read_data: reader_effective
    define can_write_data: writer_effective<i>4</i>
    define can_drop: modifier_effective
    define can_vend_maintain: maintenance<i>5</i></code></pre>

</div>
<div>

<ol class="marks">
<li>An edge. The catalog writes it when the table is created.</li>
<li>A rung. In brackets: what a grant may name.</li>
<li>Higher rungs count, and so does the same right on the parent.</li>
<li>What a door asks. No grant can name a <code>can_…</code>.</li>
<li>Held by the maintenance account alone. An owner does not have it.</li>
</ol>

**owner** grants · **modifier** drops, restores, renames · **writer** writes rows · **reader** reads rows · **describer** sees the name and columns

</div>
</div>

**A grant is stored once, where it was made.** A reader of `research$bronze` reads a table created there tomorrow, and no tuple is written for it.

<p class="src">packages/lakehouse/src/lakehouse/governed/auth/model.fga · type table</p>

<!--
Beside the ladder stand rungs that give one thing: creator, registrar (on a warehouse), maintainer, classifier and tagger. A pipeline
that marks the version it vetted needs tagger, not modifier.

The door asks can_drop and not modifier, so what a rung includes can change in the model and no door changes. The audit record also
tells a drop from a rename: both ask a verb of their own.

ADR 0227 has the ladder. Its rejected option was to make every rung grantable on a project, so that read could be given project-wide.
A project gives two data rungs, modifier and describer.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0227-a-describer-sees-without-reading-and-a-modifier-runs-the-lifecycle-without-granting.md`
-->

---

# The tuples behind one table

```text
user                                        relation        object
user:dex~alice                              admin           project:research
warehouse:research                          child           project:research
project:research                            project         warehouse:research
namespace:ba2ee7de…                         child           warehouse:research
user:dex~alice                              owner           namespace:ba2ee7de…     research$silver
warehouse:research                          parent          namespace:ba2ee7de…
table:965c6af7…                             child           namespace:ba2ee7de…
role:2d9f248b…#assignee                     writer          namespace:ba2ee7de…     ← the only grant to the team
user:dex~alice                              owner           table:965c6af7…         research$silver$segments
namespace:ba2ee7de…                         parent          table:965c6af7…
user:dex~alice                              owner           role:2d9f248b…          audio-team
project:research                            project         role:2d9f248b…
user:dex~erin                               assignee        role:2d9f248b…
```

<div class="cols">
<div>

**Each step down is stored in both directions.** OpenFGA follows a tuple from object to user only. `parent` carries rights down; `child` lets Bob, who reads one table, see the namespace and the warehouse on the way to it.

</div>
<div>

**Alice owns what they created.** The catalog writes `owner` for a person, before the object exists. A create that fails takes its tuples back.

</div>
</div>

<p class="src">captured: GET /management/v1/access/tuples?object=… for the five objects; names added at the right</p>

<!--
Two tuples are left out: the warehouse's second child, research$bronze, and the project's admin_revision, which grants nothing. The slide
on two admins shows what that one is for.

ADR 0240 chose the project's child edge. A stranger's check on the project would otherwise have to come from another query.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/object_grants.py`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`
-->

---

# One check, resolved: may Erin append?

![w:1150](assets/06-resolve.svg)

**Three tuples make the yes, and none of them names the table and Erin together.** Take Erin out of the role, and the next append is refused on every table of the namespace.

<p class="src">captured: POST /management/v1/access/expand for can_write_data on research$silver$segments; the path that holds is drawn</p>

<!--
The expand door answers the whole tree: every branch of every "or", with the users found at its leaves. It asks can_administer_authz on
the estate. The owner of a table has a narrower view of the same thing, access/graph.

OpenFGA walks the branches in parallel and stops at the first yes. Alice's yes comes from the first level: they own the table.

Sources: `services/catalog/src/catalog/api/v1/endpoints/access_admin.py`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# What a check costs OpenFGA

![w:1010](assets/06-reads.svg)

<div class="cols">
<div>

**A no is the dearest answer.** A yes stops at the first grant that is found. A no has looked at every rung on every level.

</div>
<div>

**The model is written for that no.** `writer_effective` reads the plain rungs on its own object and itself on the parent. With each rung written as "the next one up", refusing <code>can_get_metadata</code> three namespaces deep took **965** reads. It now takes **67**.

</div>
</div>

<p class="src">captured: median of 30 checks of can_read_data, datastore_query_count in OpenFGA 1.23.1's log, table in one namespace, no cache · 67 and 965: model.fga, on 1.18.3</p>

<!--
The count of a yes varies from run to run, since the branches race: 4 to 10 for a grant on the table itself. The no was 36 each time.
On this machine the medians were 2.8 ms for the first bar and 4.3 ms for the last.

A test holds the shape: one namespace more adds the same number of reads each time, and does not multiply them.

A refusal on a container was worse, since a container is seen by whoever holds a grant anywhere beneath it. ADR 0237 replaced that check
with two questions, on the slide after next.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `packages/lakehouse/tests/test_each_level_adds_the_same_reads_to_a_refusal.py`
-->

---

# The question as it is sent

<div class="cols wide-left">
<div>

<p class="filename">POST /stores/…/check</p>

<pre><code>{
  "tuple_key": {
    "user": "user:dex~erin",
    "relation": "can_write_data",
    "object": "table:965c6af7-001b-4648-…"<i>1</i>
  },
  "authorization_model_id": "01MAVJRS302R0M…",<i>2</i>
  "context": {
    "current_time": "2026-12-27T11:04:34.204661+00:00"<i>3</i>
  },
  "consistency": "HIGHER_CONSISTENCY"<i>4</i>
}</code></pre>

</div>
<div>

<ol class="marks">
<li>The uuid the name resolved to in this request.</li>
<li>The model this process loaded. A newer model in the store does not change its answers half-way.</li>
<li>The time a grant's end is judged at. A tuple that carries <code>current_time</code> itself is refused: the stored value would win.</li>
<li>Past OpenFGA's caches. With the default, OpenFGA went on answering yes for a reader who had been revoked.</li>
</ol>

</div>
</div>

**No cache, so each request pays for its checks.** The alternative is a revoke that takes effect some seconds later, on some replicas. Doors that ask about many objects send up to 50 questions in one request instead.

<p class="src">captured in a trace · packages/lakehouse/src/lakehouse/governed/fga_reads.py · check_fga_user, _fresh_read_options</p>

<!--
In a batch, one question OpenFGA answers with an error fails the whole call with 503. The SDK reports such a question as allowed=False,
which would read as a refusal and, in a listing, as a table that is not there.

What happens when OpenFGA is away, the retries and the breaker, is deck 12's.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`
-->

---

# 403 or 404: what a refusal may tell

![w:1010](assets/06-hidden.svg)

**Bob reads one table of `research$bronze`, so they get 404 for the one beside it**, in the words a name that never existed gets. A caller who sees nothing above the name gets 403 for both.

<p class="src">traced: Bob describes research$bronze$stations · services/catalog/src/catalog/api/authz/decisions.py · refuse_as_absent</p>

<!--
The captured answers, all to Bob:

- 403 can_get_metadata required on table:research$bronze$recordings, with no grant anywhere
- 200 on recordings, once they are its reader
- 404 table 'research$bronze$stations' not found
- 404 table 'research$bronze$nothing' not found, a name that never existed
- 403 can_write_data required on table:research$bronze$recordings, for an insert: they see the table, so they are told what is missing

A stranger's 403 tells nothing either: it is the same for a table that is there and for a name that is free.

The 404 is given only where OpenFGA answers the second round of questions. If it does not, the first answer stands: 403.

Why not 403 always: Bob's listing leaves stations out. A 403 for it and a 404 for a name that is free would list the hidden tables one
guess at a time.

The audit record tells the two apart for the operator: a name that holds nothing is recorded with reason no_such_object.

Sources: `services/catalog/src/catalog/api/authz/decisions.py`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `docs/adr/0237-the-root-listing-narrows-its-warehouses-by-openfgas-whole-list.md`
-->

---

# A listing judges every row it answers

<div class="cols wide-left">
<div>

<pre><code>cursor, size, judged = after, min(LISTING_BATCH, limit), 0
while True:
    fetched = await fetch(cursor, size + 1)<i>1</i>
    batch, more = fetched[:size], len(fetched) > size
    …
    shown = await seen_among(authz, relation, …)<i>2</i>
    judged += len(batch)
    for offset, ((key, item), stays) in …:
        if not stays:
            continue
        page.append(item)
        if len(page) == limit:
            _audited(…, judged=judged, served=len(page))
            return page, key if … else None
    if not more or judged >= MOST_JUDGED:<i>3</i>
        _audited(…, judged=judged, served=len(page))
        return page, batch[-1][0] if more else None<i>4</i>
    cursor, size = batch[-1][0], min(LISTING_BATCH,
                       size * 2, MOST_JUDGED - judged)</code></pre>

</div>
<div>

<ol class="marks">
<li>The next names, in order. For this page they are read from <code>__manifest</code>.</li>
<li>One batch check: which of them may the caller see?</li>
<li>1,000 judged is the end of the page, full or not.</li>
<li>The key to go on from may name a hidden table, so it leaves the catalog encrypted.</li>
</ol>

<p class="filename">the audit record of Bob's page</p>

```text
audit.action     authz_listing
audit.judged     2
audit.served     1
```

</div>
</div>

**A page may be short, or empty, while more follow.** On an estate of 150,003 tables, a caller who sees three got 503 at the 300 s limit. OpenFGA is now asked first for the list of what they see: 3 checks and 0.07 s.

<p class="src">services/catalog/src/catalog/api/authz/visible_pages.py · judged_rows · measurements: ADR 0237</p>

<!--
The record says how many were left out, never which.

The measurement is of GET /management/v1/tables, the list of all tables. The listing of one namespace is bounded and not narrowed, so a
caller who sees one table of very many there reads several empty pages.

OpenFGA's ListObjects gives what a caller sees, but stops at 1,000 results and at a deadline, and answers 200 either way. So a list that may be cut
is not used for narrowing, and each table that is served is still checked by itself: a wrong list can hide a table and never show one.

Sources: `services/catalog/src/catalog/api/authz/visible_pages.py`, `services/catalog/src/catalog/api/pagination.py`, `docs/adr/0237-the-root-listing-narrows-its-warehouses-by-openfgas-whole-list.md`
-->

---

# One grant, call by call

![w:1010](assets/06-grant.svg)

**The event is filed before the tuple is written.** If the catalog dies between the two, the filed row is still there: the relay looks whether the tuple stands, and announces it or drops the row. Deck 5 has the states.

<p class="src">traced: Alice makes Bob a reader of research$bronze$recordings · endpoints/access.py · _change_access, _change_on, _stored</p>

<!--
The name lookups are left out: they are the ones on the 403-or-404 slide. So are the two bookkeeping statements around the event: a look
for an older row that is still open, and the UPDATE to state sent after the publish.

A grant that already stands ends at the read. The answer is changed: false, it is audited with changed "nothing", and nothing is announced.

A revoke is the same sequence with can_revoke_grant and a delete.

On a namespace, a warehouse or a project the write happens while the object's row is held, so a delete of the object cannot miss the
tuple.

Sources: `services/catalog/src/catalog/api/v1/endpoints/access.py`, `services/catalog/src/catalog/api/announcing.py`, `packages/lakehouse/src/lakehouse/governed/fga_writes.py`
-->

---

# Who may hand on a right, and which

<table class="plain tight">
<tr><td><strong>who holds what on the table</strong></td><td><strong>asks to</strong></td><td><strong>captured answer</strong></td></tr>
<tr><td>Bob: <code>reader</code></td><td>make Carol a reader</td><td>403 can_grant_reader required on …</td></tr>
<tr><td>Bob: <code>reader</code>, <code>pass_grants</code></td><td>make Carol a reader</td><td>200</td></tr>
<tr><td></td><td>make Carol a writer</td><td>403 can_grant_writer required on …</td></tr>
<tr><td></td><td>take Carol's reader back</td><td>403 can_revoke_grant required on …</td></tr>
<tr><td>Dave: <code>writer</code> for 4 h, <code>pass_grants</code></td><td>make Carol a writer</td><td>403 can_grant_writer required on …</td></tr>
<tr><td>Frank: <code>manage_grants</code>, no data</td><td>make Gina a reader</td><td>200</td></tr>
<tr><td></td><td>make Frank a reader</td><td>403 a grant may not raise your own access</td></tr>
</table>

<div class="cols">
<div>

```text
define can_grant_reader: manage_grants
    or (reader_effective and pass_grants)
define can_revoke_grant: manage_grants
```

</div>
<div>

**`pass_grants` hands on what its holder has, and only for good.** The check for Dave is asked with the clock at 9999-12-31, when every temporary right has ended. Bob cannot revoke, because a tuple does not record who granted it.

**`manage_grants` gives out any right**, but not to its holder.

</div>
</div>

<p class="src">captured · services/catalog/src/catalog/api/authz/grant_authority.py · authorize_grant, refuse_self_elevation</p>

<!--
Frank holds manage_grants on the warehouse, and it reaches the table from there.

Frank's own case is asked in code, since OpenFGA has no way to say "the grantee is not the caller". It holds for a role Frank is in, too.
Frank can still make Gina a reader, and Gina could do them a favour; the rule stops one person acting alone, and the audit trail shows
the pair.

An owner has manage_grants, unless the namespace or warehouse above has managed access switched on. Then owners keep their data rights
and only holders of manage_grants grant.

A role of another project is refused with 400: its own managers would decide who gets in.

Sources: `services/catalog/src/catalog/api/authz/grant_authority.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`
-->

---

# A grant that ends by itself

<div class="cols">
<div>

<p class="filename">model.fga</p>

```text
condition non_expired_grant(
    current_time: timestamp,
    grant_time: timestamp,
    grant_duration: duration) {
  current_time < grant_time + grant_duration
}
```

<p class="filename">the tuple, as stored</p>

```json
{"user": "user:dex~carol", "relation": "reader",
 "object": "table:cb0861b8…",
 "condition": {"name": "non_expired_grant",
  "context": {
   "grant_time": "2026-12-27T10:10:34.417944+00:00",
   "grant_duration": "4h"}}}
```

</div>
<div>

<table class="plain tight">
<tr><td><strong>asked: can_read_data</strong></td><td><strong>answer</strong></td></tr>
<tr><td>now</td><td>200 on describe</td></tr>
<tr><td>with the clock 3 h on</td><td><code>"allowed": true</code></td></tr>
<tr><td>with the clock 5 h on</td><td><code>"allowed": false</code></td></tr>
</table>

**Nothing has to run at the end.** No timer deletes the tuple. It stays in the store and stops counting.

**On a table, three relations take no time limit:** `owner`, `manage_grants` and `pass_grants`. Whoever held one for an hour could make a grant that lasts.

**Only an estate administrator makes one today.** The grant doors of a table, a namespace, a warehouse or a project take no time limit.

</div>
</div>

<p class="src">packages/lakehouse/src/lakehouse/governed/auth/model.fga · POST /management/v1/access/tuples, /check</p>

<!--
If a check carried no current_time, OpenFGA would answer no for a grant that is still good, without saying why. So one function adds it to every read
(condition_context).

A grant made permanent at a grant door replaces the timed one. OpenFGA cannot do that in one write, so the old tuple is deleted first. A failure in
between leaves the person with no grant, never with too much, until the call is repeated.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/src/lakehouse/governed/fga_writes.py`, `services/catalog/src/catalog/api/v1/endpoints/access_admin.py`
-->

---

# Two administrators remove each other

![w:1120](assets/06-two-admins.svg)

<div class="cols">
<div>

<p class="filename">Alice's write; Harry's moves the same revision</p>

```text
delete  user:dex~harry  admin           project:research
delete  revision:2      admin_revision  project:research
write   revision:3      admin_revision  project:research
```

</div>
<div>

**OpenFGA takes a write whole or not at all.** Each request read two admins and saw no danger. The second write tries to delete `revision:2`, which is gone, so it fails. Read again: Alice is the last one, and Harry gets 409.

</div>
</div>

<p class="src">traced: two DELETE …/members sent at once · services/catalog/src/catalog/services/project_admins.py · withdraw</p>

<!--
Harry's answer: "user:dex~alice is the last administrator project:research reaches — grant another admin first, or nobody will be able to
administer or delete it".

Starts are from the trace; the ends of the spans are when the same request made its next call.

The same revision guards role changes, since an admin may hold the right through a role. "Reaches" means a person: a project whose admin
is an empty role has none.

ADR 0213 looked at the model for this and found no way: no relation can say "at least one person". A lock in Postgres would not cover it either, since
the tuple is in OpenFGA; the store that holds the truth arbitrates.

Two tries, then 409 for the caller to send again.

Sources: `services/catalog/src/catalog/services/project_admins.py`, `packages/lakehouse/src/lakehouse/governed/fga_writes.py`, `docs/adr/0213-a-projects-administrators-are-everyone-its-admin-reaches-through-its-roles.md`
-->

---

# What a revoke stops, and when

![w:1120](assets/06-after-a-revoke.svg)

<div class="cols">
<div>

**The catalog says no from the next request on.** Bob's token is still valid and still says who they are. It opens what other grants open.

**What Bob handed on stays.** Carol is still a reader until somebody with `manage_grants` revokes that too.

</div>
<div>

**A credential already handed out runs to its end.** The object store checks it without asking the catalog. The default is 15 minutes, the shortest an STS exchange gives, and the longest a deployment can set is 12 hours.

</div>
</div>

<p class="src">captured: vended 11:04:35, valid until 11:19:35; the revoke 0.1 s later; the two refusals after it · core/vending.py, LANCE_VENDING_TTL_SECONDS</p>

<!--
The axis is drawn as if the revoke came half a minute after the vend.

Not captured: that the old credential still opens files. It follows from how such a credential works. The store checks its signature and
its expiry, and nothing in the catalog calls one back.

A writer's credential runs on in the same way. Its holder can still put data files under the table's prefix for those minutes. They cannot
commit them, since the commit asks the catalog, which says no.

Carol's grant was in the store after Bob's revoke: deleting Carol, below, found and revoked it.

A request that has passed its check finishes.

For someone who leaves, the estate administrator deletes the principal: DELETE /management/v1/access/principals/dex~carol answered
{"revoked": 1} and a record of who did it and when. It revokes every grant to Carol, on any object, and is refused with 409 when Carol is
a project's last admin. It does not end Carol's sign-in, which is the identity provider's.

A deployment that must close the 15 minutes classifies a column of the table: then no client is vended a credential for the table, and every
read goes through the catalog (deck 4). The maintenance account still gets its own.

Sources: `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`, `services/catalog/src/catalog/api/v1/endpoints/access_admin.py`, `chart/values.yaml`
-->

---

# The first administrator comes from git

<div class="cols">
<div>

<p class="filename">declaration.json, a mounted ConfigMap</p>

```json
{"admins": ["corp~alice"],
 "roles": [
  {"principal": "kubernetes~system:serviceaccount:
       lakehouse:sjobod-sa-maintenance",
   "relation": "reclaimer"},
  {"principal": "kubernetes~system:serviceaccount:
       sjobod-operator:sjobod-operator",
   "relation": "operator"} … ]}
```

<p class="filename">the log, after git replaced Alice by Bob</p>

```text
declaration_converged
  grants_written=2 grants_revoked=2 failed=[]
```

</div>
<div>

<p class="filename">declaration_converge.py, every 60 s</p>

<pre><code>for grant in sorted(wanted, key=_order):
    if (grant.user, grant.relation) in held[grant.object]:
        continue<i>1</i>
    if not await self._attempt("grant", …):
        ungranted.add(grant.object)
for grant in sorted(recorded - wanted, key=_order):<i>2</i>
    if grant.object in ungranted:
        continue<i>3</i>
    await self._attempt("revoke", …)</code></pre>

<ol class="marks">
<li>It stands already. One that somebody made at a door is not recorded, so it stays when git drops it.</li>
<li>Only what this loop wrote itself, as <code>sjobod.declared_grants</code> records.</li>
<li>If Bob's grant failed, Alice's is kept: never an estate with nobody.</li>
</ol>

</div>
</div>

**There is no break-glass password.** Whoever can merge to the estate's git can name an administrator, and that is the way back in.

<p class="src">services/catalog/src/catalog/api/declaration_converge.py · _Converger._grants · services/declaration.py</p>

<!--
The estate object sits above every project and gives no right on any project's data. An estate administrator can read and write any tuple,
though, so they could give themselves access; that write is audited as any other.

Two more revokes follow in the same pass, for grants the loop did not write. `operator` on the estate is granted here and at no door, so
whoever holds it without being declared loses it. And the release's own accounts lose any machine role git does not name.

The projects, warehouses, roles and grants of tenants are declared as Kubernetes resources, which the operator applies: deck 11. A role
or a grant from there answers managed_by: git. The doors refuse a change to such a project's, warehouse's or role's own settings. A grant from
git can be revoked at a door, and the operator makes it again: deck 11 shows that.

ADR 0206 turned down a bootstrap Job: a second writer with a credential of its own, and no record of what a run changed.

Sources: `services/catalog/src/catalog/api/declaration_converge.py`, `services/catalog/src/catalog/services/declaration.py`, `chart/templates/catalog-declaration.yaml`, `docs/adr/0206-the-tenant-stays-above-the-warehouse-names-belong-to-the-warehouse-and-the-catalog-converges-what-git-declares.md`
-->

---

# The record one grant leaves

<div class="cols wide-left">
<div>

```text
audit.id        01a2b72c-7276-74ac-ac50-5e497754ff1b
audit.action    authz
audit.outcome   allow
audit.trace_id  27d66f5e2d7ebf950f80daddf1fef075
audit.route     POST /management/v1/table/{id}/access/grant
audit.subject   dex~alice
audit.resource  table:16d08e1f-acf3-46fd-a43e-111704e18e24
audit.table     research$bronze$recordings
audit.relation  can_grant_reader
audit.grantee   user:dex~bob

audit.action    access_tuple_write
audit.outcome   success
audit.trace_id  27d66f5e2d7ebf950f80daddf1fef075
audit.relation  reader
audit.grantee   user:dex~bob
audit.origin    grant_api
```

</div>
<div>

Four records carry one `trace_id`: **who** was recognised (`authn`), **what** was decided (`authz`), the **tuple** that was written, and the **act** (`access_grant`).

**The resource is the uuid**, so one query finds the grants, the reads and the refusals of a table through all its renames.

**A refusal is recorded too**, with the right that was missing. So is a row read, with the version and the columns.

**A record travels as a log line, and a log line can be lost.** Each is therefore also counted, in the metric `audit.records`. An alert compares the count with what the gateway took in.

</div>
</div>

<p class="src">captured; the second record's own id, and the route, subject and object it repeats, are left out · packages/lakehouse/src/lakehouse/governed/audit.py · audit</p>

<!--
Turned down: write the record in the same transaction as the act. The tuple is in OpenFGA and the rows are in the object store, so there is no such
transaction for most acts, and a read would then need a database write.

Two kinds of record name the table and not the uuid: the write judge's (write_judge), and the refusal of a name that holds nothing.

Every action has a model of its fields. A record that does not fit it is still written, and an error is logged that names the field.

The logger is lance.audit, a scope of its own, so the platform's gateway can route it to a store with other rights and other retention.

Sources: `packages/lakehouse/src/lakehouse/governed/audit.py`, `packages/lakehouse/src/lakehouse/governed/audit_records.py`, `docs/audit-records.schema.json`, `docs/architecture/deployment.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
