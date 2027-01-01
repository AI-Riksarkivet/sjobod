# Grant provenance — answering "who GAVE this grant?"

`list_users` answers *who has* a grant. Nothing in OpenFGA answers *who gave it*, and that is a
property of the system rather than a gap in this estate:

- **A tuple cannot carry its grantor.** A tuple is `(user, relation, object)` and a condition context
  is evaluated, not stored. There is no field for "granted by".
- **`read_changes` cannot attribute an actor.** The changelog reports that a tuple was written and
  when, never by whom.
- Lakekeeper hits the identical wall and leans on its audit events for the same reason. Nobody has
  solved this inside OpenFGA.

The consequence, if nothing else recorded it, is that an access review could enumerate every holder
of `warehouse:acme-wh#owner` and be unable to say who granted any of them.

## The sanctioned method: join on the grant's own identity

Sjöbod records provenance at the door, so **no timestamp correlation against the OpenFGA changelog is
needed** — the audit row carries all four coordinates of the grant, and a review joins on those.

`POST /management/v1/{type}/{id}/access/grant` (`catalog/api/v1/endpoints/access_grants.py`) emits:

| audit field | meaning |
| --- | --- |
| `audit.action` | `access_grant` / `access_revoke` |
| `audit.outcome` | `success` / `failure`; a refused caller's attempt is an `authz` record with outcome `deny`, which carries `audit.grantee` too |
| `audit.subject` | **the GRANTOR** — the verified OIDC principal that made the call |
| `audit.grantee` | who received it (`user:bob`, or a userset like `team:x#member`) |
| `audit.relation` | which rung (`owner` / `writer` / `reader` / …) |
| `audit.resource` | the object as OpenFGA holds it (`table:<uuid>`: the uuid `db1$users` resolves to, its `sjobod.uuid` in DescribeTable — ADR 0173 §8) |

Each tuple written also leaves an `access_tuple_write` record, whose `audit.ends_at` says when a time-limited grant ends; it
is absent from a lasting one. Only the raw tuple door gives a grant a limit, and it writes no `access_grant` record. An
`access_tuple_delete` names the end only where the catalog had read the tuple first, never for a revoke.

So the review query is a direct filter, not a correlation:

```sql
-- "who granted bob writer on db1$users, and when?"
SELECT timestamp,
       json_get_string(log_attributes, '["audit.subject"]') AS granted_by,
       json_get_string(log_attributes, '["audit.outcome"]') AS outcome
FROM lance_audit
WHERE timestamp > now() - INTERVAL '30 days'
  AND json_get_string(log_attributes, '["audit.action"]')   = 'access_grant'
  AND json_get_string(log_attributes, '["audit.resource"]') = 'table:<uuid of db1$users>'
  AND json_get_string(log_attributes, '["audit.grantee"]')  = 'user:bob'
  AND json_get_string(log_attributes, '["audit.relation"]') = 'writer'
ORDER BY timestamp DESC;
```

This is the development estate's store: its gateway sends the `lance.audit` scope to a table of its own in GreptimeDB,
`lance_audit`, with the fields in one JSON column. A name that holds dots stands in brackets and quotes, or it is read as a
path and answers null. A platform with another store asks the same fields there. `configure_audit(enabled=…)` gates the
stream at the logger, so a service with audit disabled emits nothing at all — check that first when a
review comes back empty, before concluding a grant was never made.

**Pinned by `services/catalog/tests/test_access_grant.py::test_the_grant_audit_row_carries_full_provenance`.** A
procedure resting on field names that nothing asserts is one refactor away from being fiction, so the
field set above is a test, not a convention.

## What this does NOT cover, and why that is a deliberate boundary

- **Grants written outside the grant API.** `seed_ownership` (a create door making its creator the
  owner: a person who may create there without a time limit) writes tuples through `fga_writes.write_tuples`, which stamps a `TupleOrigin`
  (`grant_api`, `seed`, …) but is a different row shape from the `access_grant` verb above. Read the
  origin when a grant has no `access_grant` row: it usually means the grant was *implied by creating
  the object*, and a project's creator is then its row's `created_by` (`sjobod.projects`).
- **Tuples written by hand** (the estate-admin editor, `fga` CLI) have no audit row by construction.
  That is the residual, and it is bounded: it requires direct store access, which is itself the
  privileged act a review should be asking about.

## Why not a sidecar record per grant

The alternative considered (diff2 F10 item 11) was a `granted_by`/`granted_at` record on the control
root beside each grant, one record per grant naming who made it and when. Rejected as redundant rather than wrong:
the audit stream already carries every field such a record would hold, with the outcome and the
failed attempts as well — and a second store would be a second thing that can disagree with the
first, on exactly the question ("who granted this?") where two answers are worse than one.

The reason to revisit it would be **retention**: the audit stream ages out on the observability
tier's schedule, while a sidecar record would live as long as the grant. If a compliance regime
requires provenance for the life of the grant rather than for the life of the log, that is the
argument that changes the decision — not convenience.
