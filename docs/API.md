# API surface

The machine-readable contract is [`catalog-openapi.json`](./catalog-openapi.json), generated from the catalog's own routes.
After changing a route, run `make openapi`, which refreshes the document and the console's client; `make openapi-check`
fails on any difference, as CI does. The fields of an audit record, per action, are in
[`audit-records.schema.json`](./audit-records.schema.json) (`make audit-schema`).

This page is the human index: which capability each endpoint group serves, and which parts are **this project's own** (★)
rather than the Lance Namespace REST specification's.

Every operation has a set name (`operationId`), so a generated client has methods a person can call: the Lance Namespace
specification's name where the operation is the specification's (`DescribeTable`), and a short name in the same style for
every other (`CreateProject`, `ReadTableChanges`). To write tables from Python without generating anything, see
[Use Sjöbod from Python](getting-started/python.md).

A request a door cannot read is `400` with code 13, and the answer names what is at fault. A field or a query parameter the
door does not define is such a fault, at every door: a misspelt `predicate` or `branch` is refused and nothing is changed
([ADR 0243](adr/0243-a-body-field-a-door-does-not-define-is-refused.md)). So is a number outside -2147483648 to 2147483647 in
a field that Lance keeps in 32 bits, such as a query's `k`.

A rename and the drop of something above the table refuse each other with `409`, code 14: a table that is being renamed has
neither of its names for a moment, and the drop would miss it. Send the refused request again.

## Catalog service

Auth: the catalog verifies each request's OIDC bearer itself (Sjöbod runs no edge process: the platform's Gateway routes
each `/api/*` prefix to its service, ADR 0165), then per-route OpenFGA relations (`can_*`). A metadata read asks the
describer rung, a read of rows the reader, a write the writer, and a drop, a policy or another lifecycle act the modifier;
handing access out is the owner's and the grant manager's (ADR 0227). Fail-closed:
an OpenFGA outage is `503`, a denial is `403`, a missing token is `401`. A table or a namespace the request names that is
missing, or that its caller may not see, is `404` at every door, code 4 or 1 (`TableNotFound`, `NamespaceNotFound`) and
worded alike, where the caller sees a namespace or the warehouse above it: a write, a create in it, a rename, a grant and
a revoke as well as a read, so a stock client's drop-if-exists succeeds. A caller who sees the object is told `403` with
the relation it lacks, and one who sees nothing above the name is told `403` whether it exists or not. The batch doors
answer `403`. A project, a warehouse, a role, a label definition
or a principal's deletion record nobody may find (absent, or one its caller may not see) is `404` code 1
(`NamespaceNotFound`: a warehouse is the first namespace level, a project, a role and a label already answer their other
refusals in the namespace's codes, and code 4 says only that a table is missing), titled `ProjectNotFoundError`,
`WarehouseNotFoundError`, `RoleNotFoundError`, `LabelNotFoundError`, `PermitNotFoundError` or `PrincipalRecordNotFoundError` (ADR 0226 §2).

**Acting under a permit (`x-lance-permit`).** A machine account presents the permit a person gave it by sending its id in
this header, once, beside its own token ([AUTHZ.md](AUTHZ.md#permits), ADR 0244). It is a
header and never a trailer: a trailer is dropped unread (RFC 9110 § 6.5), so the request is judged as one without a permit.
These doors take it, and every other door answers 403 to a request that carries it:

| Rung the permit needs | Doors |
| --- | --- |
| `describer` | `POST /v1/table/{id}/describe` and `/exists`, `POST /v1/namespace/{id}/describe` and `/exists`, `GET /v1/namespace/{id}/list`, `GET /v1/namespace/{id}/table/list`, `GET /v1/table`, `POST /v1/table/{id}/version/list` and `/version/describe`, `POST /management/v1/table/{id}/access/my-permissions` and the same for a namespace |
| `reader` | `POST /v1/table/{id}/count_rows`, `/query`, `/explain_plan` and `/analyze_plan`, and the storage credential a table's describe gives |
| `writer` | `POST /v1/table/{id}/insert` and `/merge_insert`; each table in `x-sjobod-inputs` needs `reader`, and the table written to has to be under every lock that table is under ([Locks](#locks)) |

That credential only reads and lasts 900 seconds, whatever `vending.ttlSeconds` says. The header is judged before the body is
read, the permit once more after it, and a write's again before each attempt to commit:

| The request | Answer |
| --- | --- |
| The header is empty, sent more than once or no uuid | 400, code 13 |
| Authorization is off | 406, code 0 |
| A person sends it | 403, code 15 |
| The permit does not exist, or is another account's | 403, code 15, both worded alike |
| The account's own permit no longer stands | 403, code 15, `type` `…/permitendederror`, `permit_state` `ended` or `expired` |
| The permit, the account or the person does not reach the object | as for a name the caller may not see, above |
| A table's describe with `vend_credentials` true, and less than 900 seconds left of the permit | 403, code 15 |
| A `page_token` made under another permit, or under none | 400, code 13 |
| An `Idempotency-Key` used under another permit, or under none | a new request, which writes again |

So after a lost answer, send the key again under the same permit. Where that permit has ended, look in the table's history
for the write before you send it under a new one.

The audit records of such a request have the account as `audit.subject`, the permit as `audit.permit` and, where the permit
exists, the person who gave it as `audit.person`. The record of the sign-in, a refused one too, names the permit presented
and no person, who is not known yet.

**What `Connection` may name.** A proxy drops each header that a request's `Connection` names, so the catalog would act
without it. A request that carries such a header is refused with 400 (code 13) at every door, with a permit or without,
unless the header is the connection's own: `Connection`, `HTTP2-Settings`, `Keep-Alive`, `Proxy-Connection`, `TE`,
`Trailer`, `Transfer-Encoding` or `Upgrade`. A proxy before the catalog that drops one leaves nothing to refuse, so an
account that must be held to permits belongs in `auth.permitOnly`.

**Audit trail (`SJOBOD_AUDIT_ENABLED`, on by default).** Every security-relevant *catalog* action —
authn success/failure, authz allow/deny (single, batch, and warehouse gates), credential vending — emits a
structured event (who / what / resource / outcome) on the dedicated `lance.audit` logger, exported over
OTLP under that instrumentation scope to the platform's gateway and queryable by `audit.action` / `audit.outcome` / `audit.subject`.
An `authz` record with outcome `deny` stands where a request, or a named part of a batch, was refused for what its caller may
do: `audit.relation` names the right it lacked, or `audit.any_of` every right asked where any one of several would have admitted
the caller, and `audit.reason` more of the ground where there is more to say. `audit.lock` is `refused` where a lock has not let the
caller, or the person whose permit it uses, past: a grant they lack besides is not told apart. It is `unknown` where OpenFGA did
not answer that, and absent where no lock refused. The caller's own answer says nothing of a lock, but where a write
names a locked input that the caller may read. A refusal on another ground leaves none: an action
the root namespace does not have, a relation its type does not grant, or a request into a deactivated warehouse, whose caller was
admitted first. One denied request is not answered as a refusal: a drop with `mode` `Skip` of a namespace its caller may neither
drop nor see is answered 200, as for a namespace that is not there, so the answer does not tell that it exists.
Every record carries `audit.format` (`2.3`), an id of its own (`audit.id`, a version 7 UUID, so a record stored twice is told
from two events), the request's trace (`audit.trace_id`) and the door it came through
(`audit.route`: its method and route template, `POST /v1/table/{id}/drop`, never the path sent; `-` for a record made
before its request was routed, its authentication, or outside a request), so a verdict on a relation several doors ask
says which door asked. The record of a grant written (`access_tuple_write`) names its time limit: `audit.ends_at` is when it ends, and is
absent from a grant with none. The record of a deleted grant (`access_tuple_delete`) names it where the catalog had read the
grant before it deleted it, as when another replaces it, its holder is offboarded or its object ends. A revoke reads
nothing, so its record has no `audit.ends_at`: the record of the write says when that grant was to end.
Who created or wrote what, and when, is also kept in the catalog's provenance rows, and in the commit
feed for as long as the commit topic's stream keeps it. Retention: the platform's OTLP gateway
(`observability.export.endpoint`, ADR 0215) routes the `lance.audit` scope to a store of
its own; the chart sets no retention, so a compliance deploy sets it on that store. In development that store is
GreptimeDB's `lance_audit` table.

[`audit-records.schema.json`](./audit-records.schema.json) is the JSON Schema of a record, one definition per
`audit.action`, generated from the models the catalog and maintenance check each record against (`make audit-schema`).
It describes the record as it is emitted: a store may turn its numbers
and booleans into text. A record that does not fit its model is still written, and an error `audit_record_off_schema` in
the operational log names the fields.

**What a SQL expression may build.** The doors `query`, `count_rows`, `explain_plan`, `analyze_plan`, `update`, `delete`,
`merge_insert`, `add_columns` and `erasure` judge every filter and expression of a request before Lance plans it, and answer 400
(code 13) naming the field and the limit it passed:

- at most 128 operators and casts, 8 nested calls, 64 nested brackets and 16,384 words, where a list of literals counts as
  one; no comment, no `$` outside quotes, no `:` slice, no named argument (`=>`);
- over the expressions of a request together, at most 32,768 literals, in lists or not, and at most 262,144 words, spaces and
  signs outside quotes; at most 1,048,576 characters outside quotes in one expression, and 4,096 expressions. Send a longer
  list of values in more than one request;
- for each row, at most 65,536 bytes that the expressions of the request add themselves, every call counted with 128, and at
  most 1,024 copies of one column. A text that is only compared (`txt = '…'`) is not counted;
- those copies times the width of the table's own columns, against a third of the pod's memory limit: on wide rows far fewer
  copies fit, and the refusal gives the bytes. `count_rows`, `add_columns` and an erasure's predicate are refused where not
  even one row at a time fits;
- `range`, `generate_series`, `array_repeat`, `array_resize`, `arrays_zip`, `arrow_typeof`, `arrow_field` and
  `arrow_metadata` are refused. `repeat`, `lpad` and `rpad` take a plain whole number, and `replace`, `regexp_replace`,
  `regexp_match`, `array_to_string` and `array_replace` a literal;
- a text or binary column counts as what it is: `concat(t, '…')` and `coalesce(a, b)` count one copy of each, and
  `regexp_replace(t, …, 'g')` one more than the replacement has characters. A column of any other type counts against the
  memory as a list whose items a function may make wider: 10 copies in `concat(v, …)`, 32 of each in `coalesce(v, w)`;
- the predicate of `any_element` is one quoted text held to the same rules, and `array_any_match` and `array_filter` take
  `x -> condition` on `x` alone. A type name or a JSON path is at most 512 characters, a path holds no `**`, and any quoted
  text nests brackets at most 256 deep;
- a JSON path holds no range of positions, such as `$.items[0 to 1]`, since over a list too short for it Lance never answers
  (pylance 15.0.0): name each position, `$.items[0, 1]`;
- `update` sets a JSON column to one quoted JSON text, `null` or another JSON column, never to a computed text.

Build larger values on your own compute and write them with `merge_insert`. These rules read the expression and never the
data, so they do not cover a crafted value inside a data file a client committed itself, or geometry text or JSON bytes
held in a column that a function then parses.

**What a text query may search for.** `query` refuses a `full_text_query` that could take more memory than one request may, a
third of the pod's memory limit, with 400 (code 13) and before Lance runs it:

- it searches for at most 32 texts, each `match` and `phrase` counted once, and a text over several columns once for each;
- every character of those texts counts as 128 KB, or as 256 KB where `fuzziness` is 1, 1 MB where it is 2, and 8 MB above
  that. In the chart's 3 GiB pod, 8,192 characters fit, or 1,024 with a `fuzziness` of 2;
- where it combines texts, each row that no full text index covers counts as 32 bytes for every text after the first, and as
  16 for every two that must both match (`must`). Build the index on your own compute, and the rows it covers are not counted.

**SQL that Lance misreads.** Lance answers some SQL as if it said something else, without an error (pylance 15.0.0), so a delete
removes the wrong rows. The same doors refuse these forms with 400 (code 13), and the message says how to write them:

| Refused | Write |
|---|---|
| text after a whole expression, a bracket closed too early: `a > 0 LIMIT 1` | one expression, joined with `AND` or `OR` |
| `a IS DISTINCT FROM b AND c` | `(a IS DISTINCT FROM b) AND c` |
| a cast to a type with a length, a size, `ARRAY` or a `FORMAT`, which Lance leaves out: `CAST(ts AS STRING FORMAT 'YYYY') = '2024'`, `STRING(2)`, `FLOAT(53)`. `DECIMAL(10, 2)` and `TIMESTAMP(3)` stand | the type alone (`DOUBLE` for `FLOAT(53)`), and a function: `date_part('year', ts) = 2024`, `left(s, 2)` |
| more in or after a call than its arguments, which Lance leaves out: `abs(a)(b)`, `coalesce(a, b ORDER BY c)`, `DISTINCT`, `OVER`, `WITHIN GROUP`, `IGNORE NULLS` | the function with its arguments alone |
| two lists of values on one column, as `IN` or as chains of `=` or `!=`: `NOT IN .. OR .. NOT IN`, under `NOT`, or holding `NULL` or columns. A test of a float for zero counts as a list. `IN .. OR .. IN`, and in a filter `IN .. AND .. IN` and `NOT IN .. AND .. NOT IN`, stand | one list of the values that stand in both, without `NULL`; `a IS NOT NULL` where none does: `a NOT IN (1, 2) OR a NOT IN (3, 4)` |
| an `IN` list on a float32 field of a struct, or of a merge's `target` or `source`, of numbers a float32 cannot hold | `x = 0.1 OR x = 0.2` |
| a time literal finer than the column's unit, or than the time that `to_timestamp_seconds` or `from_unixtime` makes of a column | a literal in whole units |
| `nvl`, `ifnull` | `coalesce` |
| a fraction such as `8.55`, which no binary fraction holds, beside a decimal, float16 or float32 column in more than a plain comparison, and a number written as text there: `price * 2 = 8.55`, `coalesce(price < 8.55, false)`, `price = CAST('8.55' AS DOUBLE)`. `price = 8.55` stands, also under `AND`, `OR`, `NOT` and brackets | the comparison outside the function, or `price * 2 = CAST('8.55' AS DECIMAL(10, 2))` |
| a comparison of a cast that narrows a decimal, or of a `TRY_CAST` that narrows an integer: `CAST(price AS INT) = 5` | `trunc(price) = 5`, or a range |
| a date, a computed time or a text with digits, beside a column whose zone is not UTC, but for a `TIMESTAMP` in a plain comparison: `ny < DATE '2024-01-01'`, `ny < make_date(..)`, `coalesce(ny = TIMESTAMP '..', false)` | the plain comparison: `ny < TIMESTAMP '2024-01-01 00:00:00'` |
| `nullif(f, 0)` on a float column, which keeps `-0.0` | `f != 0` |
| a small integer column compared with arithmetic between numbers: `small = 100 + 100` | `small = 200` |
| a JSON path filter with `\|\|`, and `json_array_length` of a path with `[*]` | one call for each condition, one array |

Beside such a column the doors take only the shapes known to be right, so they also refuse some that Lance would answer right,
such as `small < 1 + 1`. Not refused, and still misread: a `CAST` between integer types whose value does not fit, which answers
as the column without the cast; arithmetic on a small integer column whose result leaves its type; `now()` beside a time column,
cut to the column's unit; a time finer than that unit which the expression puts together, as `concat('2024-01-01 12:00:00',
'.5')`; `nullif(a, b)` of floats where `b` is a computed zero; `json_array_length` of a path that names several values, as
`$.items[0, 1]`; and a JSON number above 2^53.

| Capability | Endpoints | Notes |
|---|---|---|
| **Namespaces** | `POST /v1/namespace/{id}/{create,describe,drop,exists}`, `GET /v1/namespace/{id}/{list,table/list}` | Lance-namespace core. An id's first segment is its warehouse (ADR 0206): `GET /v1/namespace/$/list` lists the warehouses the caller may see (`lance_catalog` is the estate's own), a one-segment id is the warehouse and answers only its reads, a namespace is `<warehouse>$<name>…` and a table `<warehouse>$<namespace>…$<table>` |
| **Tables — lifecycle** | `POST /v1/table/{id}/{create,declare,register,deregister,drop,rename,restore}`, `GET /v1/table` | create centralizes the 2.2 + stable-row-ids invariant. `create` and `register` refuse a field with the key `lance-encoding:packed` or `packed` (400), since Lance can answer a read of one field of a packed struct with another field's values. `create` and `declare` ask `can_create_table` on the parent (a `creator` or a writer), `register` asks `can_register_table` there (a modifier) and on the warehouse (a `registrar`, or a modifier of the warehouse), since it attaches files that already lie anywhere in the warehouse's bucket; a refusal on either says nothing about what lies at the location. A person who holds the right asked (for `register`, both) without a time limit becomes the table's owner; otherwise nobody is made owner, and the namespace's owners own it. A namespace's `create` does the same. `drop` with `?purge=true` while the table's warehouse keeps a recovery window asks `can_skip_recovery_window`, and a namespace cascade with `?force=true` that meets a protected descendant asks `can_override_descendant_protection` on the namespace: both are the warehouse owner's (its owner and its project's admins), so a modifier is refused 403 with nothing changed. Neither right ends a namespace for good while the trash holds something dropped from it that is not released: that is refused 409 (code 3) for everybody, `holds` naming it, by `drop` and by a `create` with `Overwrite`; `force` over the dropped object's own protection asks nothing more than the drop. A `rename` within its namespace asks `can_drop` on the table and `can_rename_within` on the namespace. One into another namespace asks `can_move_under_same_locks` on the table and `can_accept_moved_table` there, and `can_move` too (the manager of every lock above the table) where a lock that holds for the table would no longer; a lock on the table goes with it. `GET /v1/table` lists the tables of every warehouse the caller may see, from the same rows and by the same rule as the table search, those of a deactivated warehouse included; `include_declared=false` leaves out the ones never written to |
| ★ **Table search** | `GET /management/v1/tables?q=&warehouse=&namespace=&label=&limit=&page_token=` | the tables the caller may see across every warehouse, found in the catalog's own table rows: `q` (at most 255 characters) matches a name holding it whatever its case, or the uuid it spells; `warehouse` and `namespace` keep the tables beneath that name, `label` those carrying a label of that name. Each match is judged on `can_get_metadata` on its own uuid, as `GET /v1/table` judges its names, so a page fills from what the caller may describe; each is answered as `{name, uuid, protected}`, `protected` being the table's own deletion protection and not its namespace's or warehouse's; in the order of the names, a page at a time behind an opaque `page_token` (a token the door did not give is refused 400). A page may be short, or empty, while a `page_token` follows. A table in the trash is not found, and one whose create, register or deregister is unfinished is found only while its name opens it |
| **Tables — read** | `POST /v1/table/{id}/{describe,exists,query,count_rows,stats,explain_plan,analyze_plan}` | `query`, `explain_plan` and `analyze_plan` refuse two fields that contradict each other with a 400 that names them. A plan of a `full_text_query` is refused 406, since Lance would plan a plain scan in its place. A query too large to answer is refused 400 with `rows_that_fit`; for a batch of vectors that is the largest `k` for each one. A filter, or an alias, that reads a plain column of large values is refused 400 when one request cannot hold them; `count_rows` answers it, since it reads fewer rows at a time. A search answers `_distance` or `_score` among the columns asked for, by name or in an expression. A vector search with an `offset` and a `filter` needs `prefilter: true`, or it is refused 400, since its pages would lose rows |
| ★ **Table size** | `GET /management/v1/table/{id}/size` | `{version, bytes, blob_bytes, complete}` for main's latest version: `bytes` is its data files and their blob files, `blob_bytes` the blob files alone (a small blob lies inside its data file), from the sizes the catalog recorded at each commit. External blobs, older versions, other branches and indexes are not counted. A data file with no record, as in a table registered with files it already had, counts at the size the table gives for it; `complete` is false when that may be too low, because the table has a blob column or gives no size for the file. `stats` answers Lance's own `total_bytes`, which leaves every blob out |
| ★ **Figures of many tables** | `POST /management/v1/tables/figures` | the size, the number of rows and the last change of up to 100 tables named in the body (`{"tables": ["acme$sales$orders", …]}`; more, or none, is refused 400): `{tables: [{name, state, size, rows, committed_at}]}`, one entry for each name in the order asked. `size` is the table size door's answer, and `rows` and `committed_at` are the `rows` and `timestamp` of the newest version in the commit log. The three are present only where `state` is `read` (`rows` not where Lance recorded no count); `declared` is a table that holds no version and of which the catalog knows none it ever held, `unreadable` one whose figures cannot be read, because its store refuses the catalog or is gone, its files are damaged or gone, its warehouse is deactivated or it changed during the request, and `not_found` one that does not exist or that the caller may not see (`can_get_metadata`), alike, also where a create, a drop or another change of the name was left unfinished and the store that tells whether the name holds a table refuses the catalog or is gone. None of them fails the others; a store, a database or an OpenFGA that does not answer is a 503. A replica serves one of these requests at a time while up to nine wait, and refuses one more 429 with `Retry-After` |
| **Tables — write** | `POST /v1/table/{id}/{insert,merge_insert,update,delete}` | server-side write path. An `update` or a `merge_insert` that would take more memory than one request may is refused 400 with `rows_that_fit`, before it writes: an update writes every column of a row again, and a merge that updates rows reads the columns it was not sent, unless a `BTREE` or `BITMAP` index on its one `on` column finds the rows. A condition of an `update`, a `delete` or a `merge_insert` that reads a plain column of large values is refused 400 too, when one request cannot hold them. A `create`, an `insert` or a `merge_insert` is refused 400 for one JSON value that would take too much memory to convert, which depends mostly on its objects, arrays and elements: at the default limits, one of more than about 500,000 objects, 3,000,000 numbers or 128 MiB of text. OPERATORS.md § "How much memory a request takes" says what fits. A `merge_insert` is refused 400 where Lance would match or store it wrongly: on a JSON column, on a field of a struct whose name a column of the table has too, and for rows that leave out some fields of a struct when one of them has the struct null, when a field left out is required or when the struct lies in a map, so send every field of the struct |
| ★ **Client-direct write** | spec: `describe`/`declare` (they vend the tier FGA grants and answer `managed_versioning=true`), `POST /v1/table/{id}/version/create`; Sjöbod extension: `POST /management/v1/table/{id}/credentials` | the client writes data, transaction and deletion files and a staged manifest with its vended credential; the catalog judges the staged version and finalizes it (ADR 0157). No data byte transits the catalog |
| **Schema evolution** | `POST /v1/table/{id}/{add_columns,alter_columns,drop_columns,backfill_column,update_field_metadata,schema_metadata/update}` | A key that changes how Lance reads a column, such as `lance-encoding:blob`, cannot be given to one once the table holds rows, and `lance-encoding:packed` and `packed` never (400). A table with a field that has either, set outside the catalog, takes only a write of rows or columns that leaves none, such as a drop of the column or a `create` with `mode=Overwrite`; any other is refused (400), an `insert` with `mode=overwrite` too, since it keeps the key. A change of columns that Lance would commit and then misread is refused 400: an added column that is only a JSON column (write `json_extract(<column>, '$')`), fields added to a column whose rows could then not be read, nested fields that get a type while they trade names, a drop of a map's key or value, and a drop of a column with a backtick in its name (rename it first) |
| **Versions / branches / tags** | `POST /v1/table/{id}/version/{create,delete,describe,list}`, `.../branches/{create,delete,list}`, `.../tags/{create,update,delete,list,version}`; Sjöbod extensions: `POST /management/v1/table/{id}/branches/{restore,deleted/list}` | where the table's warehouse keeps drops for a while, the three deletes ask `can_discard_history`; `branches/delete` hides the branch until its deadline (`?purge=true` destroys it at once; `catalog.branchTrash.enabled=false` makes every delete final), `branches/restore` (`can_drop`) brings it back with its commits, and `branches/deleted/list` (a metadata read) lists what can be restored, with for how many days a branch deleted now is kept as `grace_days` (ADR 0229); `version/delete` never removes the current version, nor a tagged or forked-from one a reclaim's history fence sees (ADR 0176); `version/create` judges and finalizes a stock client's staged version (`describe` and `declare` answer `managed_versioning=true`, ADR 0157) |
| **Indexes** | `POST /v1/table/{id}/{create_index,create_scalar_index,index/list,index/{name}/drop,index/{name}/stats}` | `create_index` and `create_scalar_index` answer 406: an index is built on the caller's compute and committed through `version/create` (ADR 0162). One that queries would be answered wrong through is refused 400: an `FM` index on a column that may hold null, and any index on a column of type null or on a field beneath a column named `null` in any case |
| **Blobs** | `GET /management/v1/table/{id}/blobs` | one blob of `column`, read without a storage credential by a reader of the rows (`can_read_data`); a blob inside a struct is named by its path (`shot.raw`, with backticks around a name that holds a dot), and a column that holds its blobs in a list is refused 400 |
| ★ **Commit log** | `GET /management/v1/table/{id}/history?limit=&page_token=` | each version of main, newest first: what Lance's transaction log says changed and when, how many rows it holds (`rows`) and how many more than the version before it (`rows_changed`, negative for fewer, absent when that version is gone), the same two for its data files (`files`, `files_changed`: a compaction of twelve files into two answers 2 and -10), for a `DataReplacement` how many files it replaced (`replacements`) and whether it changed values (`data_change`), and what the catalog's provenance rows hold of it: its own name for the operation (`recorded_operation`, such as `merge_insert` where Lance's `operation` is `Update`) and who committed it (`author`, `person` and `permit` where the author wrote under a [permit](AUTHZ.md#permits): who gave it, and its id, and the `run_id`, `job_namespace` and `job` its writer named; each absent where none is recorded, ADR 0231). `limit` (1 to 200) bounds one page; `page_token` is the last version a page served and the next starts below it, so every version is reachable; a token that is not a version number is refused 400. The describer's (`can_get_metadata`); a delete's or an update's `predicate` only for a reader of the rows (`can_read_data`), anyone else told that there is one (`predicate_hidden`) |
| ★ **Lineage** | `GET /management/v1/table/{id}/{upstream,downstream}?depth=` (1 to 20, at most 500 tables), `GET /management/v1/table/{id}/provenance?version=&branch=` | what a table was written from and what was written from it, and the run behind one version or, without `version`, behind the last commit that changed the table's rows or columns; every table in an answer is judged on `can_get_metadata`, and one that has ended (its drop released, or deregistered) is shown to the admins of the project it was in and of the estate; one the caller may not see is left out with `complete: false`, and a table reached only through one is marked `via_hidden: true` ([LINEAGE.md](LINEAGE.md)) |
| ★ **Commit feed** | `GET /management/v1/commit-events?since=&limit=&table=&namespace=` | the announcements of commits a pipeline or a notifier follows: `{events: [{seq, event}], cursor, reset}`, each event served as signed to a caller holding `can_get_metadata` on every table it names, or to the event-feed account (`event_reader`) whole; 429 with `Retry-After` when a replica serves too many pages at once, and 503 when the bus cannot be read. The cursor rule, the limits and the event's fields: [COMMIT-EVENTS.md](COMMIT-EVENTS.md) |
| **Batch** | `POST /v1/table/{batch-commit,version/batch-create}` | 406: the catalog judges and finalizes one table version at a time |
| ★ **Data contract** | `POST /management/v1/table/{id}/contract/{set,describe,delete}` | a table's ODCS v3 contract, set by its owner or a modifier (`can_set_contract`); a commit that drops, renames, retypes or loosens a contracted column is refused 409 code 19, and a quality or freshness rule is refused 406 ([DATA-CONTRACT.md](DATA-CONTRACT.md)) |
| ★ **A project's commits** | `GET /management/v1/projects/{id}/commits?limit=&page_token=` | the commits the catalog recorded on the project's tables, newest first: `{project, commits: [{table, uuid, standing, version, branch, operation, author, person, permit, run_id, job_namespace, job, committed_at}], complete, page_token}`, `branch` null for main, `person` and `permit` null but for a write under a [permit](AUTHZ.md#permits). Answered to whoever may read the project, anyone else the missing project's 404. Each commit is judged on its table's `can_get_metadata`: one the caller may not see is left out and the page says `complete: false`, which every page says to a caller who is shown only part of the project. A dropped table's commits are listed under its last recorded name with `standing: false` until its drop is released, which revokes every grant on it. A table whose drop was released, or that was deregistered or removed with its warehouse, is not listed and does not make a page incomplete. A page may be short, or empty, while a `page_token` follows |
| ★ **Labels** | `GET /management/v1/projects/{id}/labels`, `POST /management/v1/projects/{id}/labels/define`, `POST /management/v1/projects/{id}/labels/{name}/delete`, `GET /management/v1/projects/{id}/labels/objects?label=`, `POST /management/v1/{table,namespace}/{id}/labels/{describe,set,remove}` | a project's admin defines its labels (a name, a scope of `namespace`/`table`, a kind of `marker`/`free_text`/`enumerated`; scope and allowed values only grow, the kind never changes, and a delete is refused 409 while any object carries the label; `define` with `renamed_from` renames the label of that name to `name`, which every object carrying it then shows, 404 when the project defines no such label and 409 code 2 when it defines another one of the new name); an object's owner or a modifier sets and removes them at `can_label`, `describe` reads them at `can_get_metadata`, `labels` holding each value and `attachments` who set it and when (`{set_by, set_at}`), both by the label's name, as `labels/objects` answers them too; each change is announced untargeted. The project's labels are read by its members, by its lock managers and by whoever may list every project; `labels/objects` by whoever the project list shows the project to, and it answers only the objects the caller holds `can_get_metadata` on, an empty list for a label the project does not define. Anyone else is answered the missing project's 404. A value, an allowed value and a description are refused 400 code 13 when they hold a control character (Unicode category Cc), a bidirectional control (U+202A–U+202E, U+2066–U+2069, U+200E, U+200F, U+061C) or an invisible character, or are not in Unicode NFC, as a name is (ADR 0173 §4); a description holds at most 1,024 characters and a label at most 1,000 allowed values. An ordinary label authorizes nothing ([ADR 0211](adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md)) |
| ★ **Locks** | `/management/v1/projects/{id}/lock-managers`, `/locks/{name}` and its `/places`, `/holders` and `/release`, `/expected-locks` | who manages a project's locks, where each lies and whom it lets in: [Locks](#locks), below |
| ★ **Project registry / tenants** | `GET,POST /management/v1/projects`, `GET,DELETE /management/v1/projects/{id}` | A tenant EXISTS when its row does — `POST` writes the row AND the `project#admin` tuple in ONE operation (the creator's; a machine identity creating a project names the person in `admin` and is never admin itself), so existence and permission cannot drift (the list is the caller's projects — every tenant for an estate observer, else those the caller holds the project's `can_get_metadata` on: its members, the holders of `role_creator`, `modifier` or `describer` on it, and whoever sees a warehouse, namespace or table in it — a page at a time, oldest first: `?limit=` and `?page_token=`, answered `{"projects": [...], "page_token": ...}`, the token `null` on the last page; create asks the estate admin's `can_create_project`, or `can_declare_projects` for one marked `managed_by: git`, and one project is read by the callers the list shows it to, anyone else answered the missing project's 404. A member and an estate observer are answered it whole. Whoever is shown it for another reason is answered the warehouses they hold `can_get_metadata` on, with `admins` and `protected_by` null; `admins` is also null, with `admins_unanswered` true, where OpenFGA did not name them all in time. A fresh project legitimately has zero warehouses). `DELETE` is gated on the project's OWN `can_administer`, refuses **409 naming its warehouses** while any remain, a warehouse deleted with its bucket's bytes kept included (purge it first), and has **no `cascade` parameter at all** — retiring a tenant must never destroy buckets transitively. `?force=true` overrides the `protected` flag ONLY, never the authz gate |
| ★ **Warehouse admin / physical multi-tenancy (#3-A)** | `GET,POST /management/v1/warehouses`, `GET,DELETE /management/v1/warehouses/{id}`, `POST /management/v1/warehouses/{id}/{activate,deactivate}`, `GET /management/v1/warehouses/{id}/statistics?namespace=` | a warehouse answers its own `delete_profile`, absent where it sets none, and `effective_delete_profile`, what a drop in it does now: `{"mode": "soft", "grace_days": n}` or `{"mode": "hard"}`, the estate's default (`LANCE_TRASH_GRACE_DAYS`) standing in where it sets none; the statistics count every table and namespace standing beneath the warehouse, or beneath `namespace` in it, **those the caller may not see included**, and the same counts for each namespace directly there that the caller may describe; gated on the warehouse's `can_get_metadata`, and on the namespace's where one is named (one the caller may not describe answers 404 code 1). project-admin (`can_create_warehouse`) provisions a bucket per warehouse, and a bucket backs one warehouse: a create naming a bucket another warehouse holds, of its project or another, is refused 409 code 2. A bucket the catalog makes carries its warehouse's mark (the bucket tag `sjobod.warehouse=<id>`), and a create naming a bucket that already stands is admitted only on that mark: one marked for another warehouse, or marked by nobody, is refused 409 code 2 with no row, grant or mark written; `"adopt_bucket": true` takes over an unmarked bucket and writes the mark, and asks `can_adopt_bucket` on the estate root (the estate's administrator alone) (LH-633); a new warehouse on a bucket that an approved external blob base lies in, or a base in a table's record, is refused 400 code 13, which names no table and no other project; a create of a warehouse whose delete is running is refused 409 code 14, to be retried once the delete has finished, and so are its `activate`, `deactivate` and protection doors; a `DELETE` of a warehouse or project protected or declared in git after the delete's checks is refused 409 code 14 with nothing changed, and its retry judges it again, and so is a `DELETE` of a warehouse while a create of it runs (a re-`POST`, or one bringing a deleted warehouse back), which holds its row until its write or its withdrawal ends the hold (through the bucket's provision, the store probe and the write), or, where that create stopped, until a request's lease and one tick of the catalog's timer have passed; the list answers the warehouses the caller can read a page at a time, oldest first (`?limit=`, `?page_token=`, `{"warehouses": [...], "page_token": ...}`); the warehouse's id is the first segment of every name in it (`POST /v1/namespace/<warehouse>$<name>/create` makes a namespace there, ADR 0206); the project must already exist (404 naming `POST /management/v1/projects` — there is no bootstrap exception). A warehouse or project git declares (`managed_by: "git"`) refuses a re-`POST`, `activate`, `deactivate`, protection and `DELETE` with 403 code 15: its declaration changes it ([OPERATORS.md § 2](OPERATORS.md)). `DELETE` gates on the **project's** `can_administer` (destroying storage is a tenant-level act), refuses **409 naming the namespaces it holds (`type` `…/containerholdserror`), the dropped tables and namespaces in its trash an undrop would still restore (`…/heldintrasherror`), or, where it keeps its bucket, the destroyed tables whose bytes maintenance has yet to delete (`…/bytesawaitingpurgeerror`)**, and takes three SEPARATE opt-ins that never share a default: `?cascade=true` drops those namespaces and ends that trash, `?purge_bucket=true` is the only thing that removes bytes, those its tables kept in other buckets included unless another table may need them (and refuses a bucket of the platform's reserve). A delete that keeps the bytes keeps the warehouse's row as its bucket's claim: the warehouse is gone at every door, a create of the same id, project and bucket brings it back, and `DELETE …?purge_bucket=true` purges its bytes and frees the bucket. `?force=true` overrides `protected` alone. When the store says that the warehouse's bucket does not exist, `?cascade=true` ends its tables, grants and trash from the catalog's own records and answers `bucket_missing: true`; without it the delete is refused 409 naming the tables (`…/containerholdserror`), data still to be deleted no longer holds the delete, and `?purge_bucket=true` purges what its tables kept in other buckets and frees the bucket's name. A table the catalog records and the bucket no longer lists, as when the bucket was deleted and made again, is refused and ended the same way; the plain delete's `holds` names the tables, or only the namespaces the bucket does list when there are any. A clone outside that reads a table refuses only a purge of a bucket that exists (409 code 19). While the store does not answer the delete is refused 503 and changes nothing |
| ★ **Maintenance policies** | `POST /management/v1/table/{id}/policy/{set,describe,delete}`, `POST /management/v1/namespace/{id}/policy/{set,describe,delete}`, `POST /management/v1/project/{id}/policy/{set,describe,delete}`, `GET /management/v1/projects/{id}/policies` | per-target compaction cadence/opt-out + old-version retention (`retention_days`/`retain_versions`; a version is also kept until every credential vended while it was current has expired), read by maintenance's per-table passes, which expire versions and list a compaction as due; on a table and a namespace set/delete are modifier-tier (`can_discard_history`, audited) and describe is describer-tier (`can_get_metadata`) and answers, for a table, the settings that govern it now and the policy they come from (`effective`), and a project's doors ask its `can_administer`; tag-pinned versions (e.g. a pipeline's `stable`) are exempt from cleanup by Lance itself |
| ★ **Access review and grants** | `POST /management/v1/{table,namespace,warehouse,projects}/{id}/access/{list,grant,revoke}` | who holds which `can_*` action, expanded through the FGA model (roles, parent cascade) via ListUsers (on a warehouse, a namespace and a project, `can_get_metadata` lists who holds it there or above, and `also_held_beneath: true` says that whoever holds a grant on something inside sees the container too and is not listed), and the doors that hand a base rung out and take it back (on a namespace and a warehouse these include `creator`, which creates tables and namespaces there and sees the container, and reads, writes and sees no table it did not make). A grant asks `can_grant_<rung>` and refuses one raising the caller's own access, a revoke asks `can_revoke_grant`, and where nothing stands under a table's or namespace's name it reaches the one in the trash that held it (`?uuid=` names one of several, 409 otherwise); a grant to a role id no role has is refused 400 code 13; the listing asks `can_review_access` on a table and a namespace (an owner's and a grant manager's) and `can_read_assignments` on a warehouse, which a project's admin holds. Each disclosure is audited as `access_review`, each grant and revoke as `access_grant` / `access_revoke` with a `grant_added` / `grant_revoked` control event naming the grantee. `GET /management/v1/{projects,warehouse,namespace}/{id}/access/declared` answers `{grants: [{grantee, relation, held, written}]}`, the rungs the declaring identity asked for there, whether the store still holds each, and whether the identity wrote it (`false` for a rung a door had granted, which its revoke leaves standing), to that identity and to a holder of `can_read_assignments` there (ADR 0235 §8) |
| ★ **Permission self-view** | `POST /management/v1/{table,namespace,warehouse,projects,classification}/{id}/access/my-permissions`, `POST /management/v1/access/my-permissions` | what the CALLER may do, and nothing about anyone else: every `can_*` the model defines on the object; no subject parameter, not audited. The per-object door asks `can_get_metadata` on the object. The batch door takes `{items: [{kind, id, uuid?, relations?}]}` (a table or namespace by name, resolved as every door resolves one, or with its `uuid` the one that held or holds the name, a dropped one included; anything else by id; every `can_*` of the kind when `relations` is absent) and answers `{results: [{kind, id, uuid, permissions}]}` in the order asked: at most 1000 (relation, object) pairs, each object's visibility among them where its item does not ask it, more refused 400 code 13; an object the caller may not see and a name nothing holds are answered every action `false` alike |
| ★ **Grants by principal and under a container** | `GET /management/v1/projects/{id}/grants`, `GET /management/v1/warehouses/{id}/grants`, `GET /management/v1/namespace/{id}/grants`, each `?user=&relation=&kind=&limit=&page_token=` | `{grants: [{kind, object, name, trashed, user, relation, since, expires_at}], page_token}` (`since` when OpenFGA stored the grant, which granting it again does not move; `expires_at` null for a grant held for good), ordered by object, each page ending at an object's last grant and reading at most `limit` objects. A project's lists one subject's grants (the caller when `user` is absent; a principal key, its stored `user:<id>`, or a userset) on the project, its roles, its warehouses and every table and namespace named in them, each named as it is now: about oneself it asks the project's `can_get_metadata`, about anyone else `can_read_assignments` there. A warehouse's and a namespace's list every grant on the container and beneath it, or one subject's, at `can_read_assignments` on a warehouse and `can_review_access` on a namespace, the rungs their access listings ask. A `relation` nobody can be granted is refused 400, and what gives nobody access is not listed: a container's managed-access switch, a lock on an object, and the table whose files another reads. Each is audited as `access_review`; an outage of OpenFGA, the catalog's database or a namespace index is a 503, never a short page. A table or namespace in the trash keeps its grants, which its undrop brings back, so each is listed under the name it was dropped with, marked `trashed: {uuid, expires_at}`; a namespace's listing shows those the caller holds `can_review_access` on, since another namespace may have held its name |
| ★ **Who am I** | `GET /management/v1/me` | the caller's own principal, estate rights and projects ([AUTHZ.md](AUTHZ.md)), with `catalog_version`, the release the running image was built as (null for a build that named none), and `read_only`, whether the read-only window is open and every write is answered 503 |
| ★ **Principal directory** | `POST /management/v1/principals/search` with `{search, limit?, page_token?}` | the principals a granter may name, found by the key, display name or email their own verified token gave at `GET /management/v1/me` (the console calls it at boot; the name is the token's `name`, else `given_name` and `family_name`, else `preferred_username`, the email its `email` where `email_verified` is true, a claim holding a character a reader cannot be shown as written left out; a machine has none; written at most once a quarter hour per principal, and at once where the token gives a name or an email the directory lacks, under a lock an offboarding of the principal takes too, and never from anything a caller sends): `search` (1 to 512 characters, no NUL; in the body, so no access log or trace span carries it) matches whatever its case, the principal whose key it spells exactly first, then by key, a page at a time behind an opaque `page_token`; `{principals: [{principal, display_name, email, kind}], page_token}`. Answered to a caller who may grant somewhere (`can_administer_authz` on the estate root, a project's `can_revoke_grant`, or `can_grant_describer` on some warehouse, namespace or table), anyone else refused 403 code 15, and audited as `principal_search` with the length of the text searched, never the text. Offboarding a principal nulls its name and email in the transaction that records the deletion, and a later sign-in of a principal with a deletion record writes neither again |
| ★ **Principal names** | `POST /management/v1/principals/names` with `{keys}` | the name and email behind each principal key asked (at most 100, each a principal key `<idp-id>~<subject>` as a grant door takes it, else 400 code 13; in the body, so no access log or trace span carries them): `{names: [{key, display_name, email}], complete}`, one entry a key in the order asked. A name is shown only where its key already is: to the person themself; to the estate admin (`can_administer_authz` on the estate root); for an assignee or an owner of a role of a project, to a caller holding `can_list_roles` there (a member or a security admin, who lists the roles and reads who is in each and who owns it); and for a member, directly or through a role, of a project, to a caller holding `can_read_assignments` there (a security admin, who lists its members). A plain member is not shown a direct co-member's name. A name is also shown to whoever may read a table that person committed to, or that an account wrote under a permit of theirs (`can_read_data`; seeing the table is not enough), on any branch and with the table in the trash; and the name of who gave a permit that covers an object in a project to who holds `can_administer` there. `complete` is false when not everything could be judged: the caller lists the members of more projects than 1,000 checks over the keys asked cover (its first projects by id are judged), OpenFGA cut a project list short, or the caller may read more tables than one list holds (1,000) and a key left unnamed committed to more tables than its share of another 1,000 checks. The status never tells a hidden principal from an unknown key (an outage is 503 code 17), and `complete` does only to a caller who reads more tables than one list holds: there it can be false because a hidden key wrote many tables, which it never is for an unknown one. A key the caller may not see, one with no profile, a machine's (the console names a service account from its key) and a departed principal's are each answered with `display_name` and `email` null. Names come only from each principal's own sign-in at `GET /management/v1/me`. Audited as `principal_names` with how many keys were asked and named, never a name or an email |
| ★ **Permits** | `GET,POST /management/v1/permits`, `GET /management/v1/permits/{permit_id}`, `POST /management/v1/permits/{permit_id}/end` | a person lets a machine account act for them on 1 to 20 tables or namespaces, each at a rung (`describer`, `reader`, `writer`) the person holds, until `ends_at`, at most 24 hours away ([AUTHZ.md](AUTHZ.md#permits)). Every object is asked at OpenFGA in one call and nothing is made unless all pass; a missing one is answered as at every door. The make takes an `Idempotency-Key`, and is refused 400 while the person has 1,000 permits standing or the account 10,000. Only a person calls these: a machine account is refused 403, and so is a make by a person who was offboarded. The body of a refused make says why in `permit_refusal`, which field is at fault in `permit_field` (`account`, `objects` or `ends_at`; absent where it is none of them) and, for an object, its place in the list from 0 in `permit_object`. `not_held` is said alike of an object that does not exist, one the caller may not see and one where the caller lacks the rung. A list is the caller's own permits; `?project=` those covering an object in a project, for who holds `can_administer` there (anyone else gets the missing project's 404), showing only the objects in projects the caller administers and the number of the others in `objects_not_shown`; `?everyone=true` all of them, for the estate admin. `ended.by` is told to whoever ended it, and to the estate admin reading another person's permit. A permit the caller may not see is 404 code 1, as one that never was (`PermitNotFoundError`). Each object is shown by uuid and by the name it had at the make. Ending an ended permit answers it as it stands. Audited as `permit_make` and `permit_end` |
| ★ **A table's tasks** | `GET /management/v1/table/{id}/tasks?uuid=` | `{trash: [...], maintenance}`: each recoverable drop under the name the caller may see, and the last maintenance pass of the table the name holds now (`attempted_at`, `outcome` `ok`, `failed` or `declined`, `failed_at` the step, `error_class` the failure's class, `declined_by` why it left the table or a branch alone, a fixed `summary`, `consecutive_failures`, and `last_removal`, `{at, versions, bytes}` of the last pass that removed anything from the table and its branches, not counting what `maintenance/run` removes), absent when no pass ran or the caller may not describe the table; never the failure's own message, which stays in maintenance's log |
| ★ **Protection, undrop and trash** | `GET,POST /management/v1/{table,namespace}/{id}/protection`, `POST /management/v1/{projects,warehouses}/{id}/protection`, `POST /management/v1/{table,namespace}/{id}/undrop`, `GET /management/v1/namespace/{id}/tasks`, `GET /management/v1/warehouses/{id}/trash` | the lock a drop turns only with `force=true` (without it 409, `type` `…/protectedtableerror` or `…/protectedcontainererror`, `protected` naming the object), the way back from a recoverable drop, and the drops under a warehouse whose name is lost. In that listing `waiting` says why a drop has not finished where a lock has to be lifted first. On a table and a namespace arming and undropping are the modifier's, and whoever sees the object (`can_get_metadata`) reads its protection and who set it |
| ★ **Change feed** | `POST /management/v1/table/{id}/changes` | the rows that changed between two versions, as Arrow IPC, gated and audited as a read of the rows |
| ★ **Erasure** | `POST /management/v1/table/{id}/erasure`, `POST /management/v1/table/{id}/erasure/{obligation_id}/verify`, `GET /management/v1/erasures` | records an obligation to erase the rows a predicate matches (`can_request_erasure`), verifies what the caller's own job rewrote, and lists the obligations; the last two ask `can_maintain` ([step by step](ERASURE.md)). A table with a field that has the key `lance-encoding:packed` or `packed` takes no delete, so drop the column or send a `create` with `mode=Overwrite` first |
| ★ **Maintenance** | `GET /management/v1/maintenance/due`, `POST /management/v1/table/{id}/maintenance/{preview,run,disarm}` | the tables a compaction or an index optimize is due on ([MAINTENANCE-JOBS.md](MAINTENANCE-JOBS.md)), an old-version cleanup previewed (`can_drop`) or run (`can_discard_history`) on demand, and Lance's own commit-time cleanup turned off on a ref (`can_maintain`) |
| ★ **Project members and roles** | `GET,PUT,DELETE /management/v1/projects/{id}/members`, `GET,POST /management/v1/projects/{id}/roles`, `GET,DELETE /management/v1/projects/{id}/roles/{role}`, `PUT,DELETE /management/v1/projects/{id}/roles/{role}/{assignees,owners}`, `PUT /management/v1/projects/{id}/roles/{role}/description` | the rungs held directly on a project, each with `since` when it stands, and its roles with who is in them (`assignees`) and who may fill them (`owners`), each a list of `{user, since}`. The person who creates a role owns it; one a machine creates or git declares has no owner. An owner, always a person, reads, fills and empties that role (`can_manage_assignees`) and nothing more: the project's security admins say who owns it (`can_manage_owners`), describe it (`can_update`) and delete it (`can_delete`). An owner may not put themself in the role (403), and whoever fills a role that holds `admin`, `security_admin` or `role_creator` on a project, itself or through a role it is in, needs that rung's `can_grant_*` there (404); `member` and the rungs on data are for whoever fills the role to hand out. The name never changes |
| ★ **Control events** | `GET /management/v1/events` | the control-plane events after a cursor, for the estate's administrator |
| **Materialized views** | `POST /v1/materialized_view/{id}/{create,refresh}` | spec-defined + FGA-typed, but the `dir` backend does not implement MVs yet (answers 406 Unsupported); dormant until Lance adds native MV support |
| **Transactions** | `POST /v1/transaction/{id}/{alter,describe}` | `describe` is the describer's (`can_get_metadata`). The properties a writer gave its commit, such as `lance.commit.message`, are shown only to a reader of the rows (`can_read_data`); for anyone else `sjobod.properties_hidden` says how many were left out |
| **Health** | `GET /livez`, `GET /readyz` | |

Maintenance has no public REST surface: its contract is the OpenLineage run reports the catalog publishes for it on
`lineage.events.v1`, and the due list. The table above leaves out the estate administrator's doors
(`/management/v1/access/*`, `/management/v1/grants/*`, `/management/v1/events-owed/*`, `/management/v1/clone-endings`), the
managed-access and decision doors, an object's `access/check` and `access/graph`, a classification's grant and revoke, a
warehouse's `validate`, and the ones the operator and maintenance call; they are in the JSON.

## Locks

A lock refuses whoever it does not let in, whatever grants they hold. [Locks](LOCKS.md) explains it from the start,
[OPERATORS.md](OPERATORS.md#12-locks) says how to run it, and
[ADR 0245](adr/0245-a-lock-takes-rows-away-in-the-authorization-model.md) has the rules. All of these doors are this project's
own (★).

| Door | What it does | Who may |
| --- | --- | --- |
| `GET /management/v1/projects/{id}/lock-managers` | lists the project's lock managers | a lock manager, whoever may appoint one, git's identity |
| `PUT`, `DELETE` at the same path, `{principal}` | appoints or removes one | the estate's admin (`can_appoint_lock_manager`) |
| `POST /management/v1/projects/{id}/labels/define` with `locked: true` | defines a lock, or renames one with `renamed_from` | a lock manager |
| `POST /management/v1/projects/{id}/labels/{name}/delete` | deletes a lock | a lock manager |
| `GET /management/v1/projects/{id}/locks/{name}` | answers the definition, the places, the cleared and the upkeep accounts | a lock manager |
| `PUT`, `DELETE /management/v1/projects/{id}/locks/{name}/places`, `{kind, id}` | places or lifts the lock | a lock manager |
| `PUT`, `DELETE /management/v1/projects/{id}/locks/{name}/holders`, `{role, principal}` | lets somebody in or takes it back, and the same for an upkeep account | a lock manager |
| `PUT /management/v1/projects/{id}/expected-locks`, `{names}` | names the locks the project expects | a lock manager, or `can_declare_locks` |
| `POST /management/v1/projects/{id}/locks/{name}/release`, `{managers}` | hands a lock of git's to the lock managers | git's identity (`can_declare_locks`) |

The project's admins and a table's owner can do none of this. Git's identity passes each of these doors, and what git declared
is changed by it alone (403 for anybody else). Each door answers once the change holds, so a clearance taken away refuses the
next request. A request that stops before its answer is finished within a minute.

**The definition.** A lock is a label of kind `marker` for both `namespace` and `table`. An ordinary label never becomes a
lock, nor a lock a label.

**Places.** A place is `{kind, id}`: a namespace with everything beneath it, or a table. A whole warehouse is refused (400). A
lift takes the `kind`, `id` and `trashed` that `GET` shows, also where the bucket is gone. `trashed: true` lifts the lock from
every table of that name in the trash, and without it none of those is reached, so a repeat changes nothing.

**Holders.** A holder is `{role, principal, ends_at?}`, a person or an account and never a role.

- `cleared` lets a principal past and grants nothing of its own. An `ends_at` more than 270 years off is refused (400).
- `upkeep` names a machine account that tends the files, and takes no `ends_at`. Where every lock on a table names it, and its
  own grants let it read and maintain the table, it is given the storage credentials it would be given without the locks.
  `describe` gives it one to compact with, and the audit record names the locks. Nobody else is given one: a cleared caller is
  answered `server_mediated` at `credentials`, and no keys at `describe`.

**What a lock manager is shown.** To find what to lock, they are listed the project's warehouses, namespaces and tables
(`GET /v1/namespace/{id}/list`, `GET /v1/namespace/{id}/table/list`, `GET /v1/table`). Of a table they see the name alone, and
every operation on the table itself answers them as for one that does not exist.

**Which locks lie on an object.** `labels/describe` on a table or namespace lists under `locks` each lock on it or above it, with
the lock's `project`, to whoever may see the object. `lies` says where: `own` on the object, `above` on a namespace above it,
and `source` on or above a table whose files a shallow clone reads, however many clones lie between them. A lock of another
project than the object's is named only to whoever may see the labels of that project. For anybody else, one entry with `lies`
alone, as `{"lies": "source"}`, stands for all such locks that lie there. No entry names the table that the clone reads.

**What a refusal says.** A read or a write that a lock refuses is a 403 in the words of a missing grant, and the audit record
says that a lock refused it (`audit.lock`). Two answers say more: one to a write that names a locked input, and one in a project
that waits for its locks (`type` `…/projectwaitsforlockserror`, for who sees the project).

**A write that names a locked input.** A write whose run names an input (`x-sjobod-inputs`, or `sjobod.inputs` in a staged commit)
is refused (403) unless the table it writes to is under every lock that the input is under, or the writer manages each lock it
lacks. `create`, `insert`, `merge_insert`, `update`, `add_columns`, `register` and `version/create` all judge it. The refusal
names the lock only to who may see the project's labels. An input the writer may not read is refused as one that does not exist
(400). A writer who names no input is not caught, and a namespace with the run rule makes them name it.

**Shallow clones, and tables that end.**

- A lock holds for the shallow clones of a locked table too, from their registration on.
- When the table ends, each lock on it or above it gets a place of its own on every clone that reads it directly. `GET` lists
  that place, and a manager lifts it there. The clone may be in another project.
- Each lock also stays on the files of a table that is deregistered, or that ends in another way that may leave them. `GET`
  lists them as `{kind: "location", id: <path>}`, and a manager lifts the lock there.
- Until then only a lock manager of the lock's project registers those files, or files that contain them or lie within them
  (403), and the new table is locked from the start. A table of another location that reads a data directory among them is
  refused (400).

**What is refused with 409.**

| Code | What |
| --- | --- |
| 14 | the registration of a clone that would make a chain of more than 8 clones, or a ring, since no lock could follow it |
| 14 | a place in a project with such a chain, in one without a lock manager, or in one where the catalog is finishing the end of a table |
| 14 | a place or a lift while a table is being moved past it. The lock holds until the move is over, and the catalog then finishes what was asked |
| 14 | the removal of the last manager while a lock lies in the project |
| 14 | a principal that was offboarded, or is being removed |
| 3 | deleting a lock while it lies somewhere |
| 3 | without `can_release_place` on it, deleting a warehouse in which a lock lies, or a project whose lock lies somewhere. Files that a locked table left stay locked after either |

**Alarms, and repairs by hand.** Each appointment of a lock manager that git does not declare raises an alarm. The tuple door
refuses every relation of a lock (403), but deletes one that no record accounts for: a `lock` relation, or a clone's `source`
relation while both tables stand (409 code 14 while the clone has a step to finish). It also refuses to write `maintenance` on a
warehouse, which opens the files under every lock, and the estate roles `reclaimer` and `reconciler` (403). It still deletes them.

**Offboarding** is never refused for a lock. It answers `projects_without_lock_manager`, every project of the estate in which a
lock lies and that nobody manages now, and a repeat answers it anew.

### Locks a project expects

A project names the locks it expects, at most 20 (`{names}`, or `expects_locks` when it is made), and waits until each of them
stands: defined, the project with a lock manager, and settled on a namespace or a table, and on every namespace that git's
definition names in `places`.

- **While it waits** nobody reads or writes a row, makes a table or gets a storage credential, the cleared and the estate's admin
  included (403 code 15). Who sees the project is told of the wait, in `detail` and by the `type`
  `https://lance.org/problems/projectwaitsforlockserror`; anybody else gets the refusal of a missing grant. A program reads the
  `type`, never the sentence. No table ends for good (409 code 14, a deregister 403). Names, columns, settings, namespaces,
  roles, grants, the lock endpoints and the trash stay open. So in a project in use, place the lock first.
- **Naming a lock that is missing** is refused 409 code 14 while the catalog finishes the end of a table of the project, which
  takes a minute, and up to 15 where a catalog pod was stopped meanwhile.
- **What it waits for**: `GET /management/v1/projects/{id}` answers `expected_locks` (`names`, `missing`, `waits`).
- **Who changes the names**: a lock manager of the project, or `can_declare_locks` on the estate. In a project that git declares,
  git's identity alone, which takes `can_declare_projects` too.
- **The places git names.** Git's identity alone sends `places` at `labels/define`: all the namespaces the lock is to lie on, in
  place of those named before, there or not yet. It is refused with 400 from anybody else, for a label and for a whole
  warehouse, and with 404 for a namespace in another project's warehouse. It places nothing, the lock's answer shows it as
  `definition.places`, and a release empties it. A lock made by hand names none, so place it everywhere before you name it.

**Release** makes a lock that git declares one of the lock doors', with its places, its holders and the lock managers named in
`{managers}` (may be empty). It lifts nothing and removes nobody, answers the lock and can be sent again. It takes
`can_declare_locks`, which only the estate's declaration gives (`operator.declaresLocks`). It is refused 409 code 14 while a
named manager is still being appointed.
