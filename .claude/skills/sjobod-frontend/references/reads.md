# Reading data

The browser calls every API itself, **same-origin**, with the signed-in person's bearer; the platform's Gateway routes
each prefix to its service (`sjobod-services-fleet`). `#lib/upstreams.ts` names the one base, the same on every estate:

| base | service | what the browser sends |
|---|---|---|
| `/api/catalog` | the catalog | its own paths below the prefix (`/api/catalog/management/v1/me`, `/api/catalog/management/v1/commit-events?…`, `/api/catalog/v1/table/{id}/query`); the catalog strips the prefix itself (`sjobod.catalogPublicPrefix`) |

**The bearer is attached in one place.** `#lib/api/client.ts` takes a provider the app installs once
(`setBearerProvider`, called by `auth.svelte.ts`), and `upstreamJSON` / `requestJSON` send it on every call;
`#lib/doors.ts::catalogJSON` is the catalog's door over it. The result is the shared `ApiResult` union: 0 unreachable, n
answered-n with the upstream's `{detail}`, 502 contract drift (a payload that fails its valibot schema).

**A schema that mirrors a generated model is declared through `mirrors`** (`#lib/api/mirrors.ts`):
`mirrors<components['schemas']['WarehouseResponse']>()(v.object({…}))` returns the schema unchanged and fails the type
check at that line when the schema outputs a field or a type the model does not declare, or refuses a value (absence
included) the model allows, so a `make openapi` that changes a model fails `bun --cwd=frontend run check`. A mirror may
leave out fields it does not read. A field the console types on purpose (an open string where the model has an enum, a
defaulted field the door always sends) is named in the second type argument, `mirrors<Model, 'field'>()`, with a
comment saying why; a named field that matches the model is an error too. A schema with no generated model (the
console's config, stored state, a form's own draft, an ODCS document) is not declared through it.

**A read gives up, a write is waited for**. `upstreamJSON` gives a GET or HEAD the poll's 8 s (`FETCH_TIMEOUT_MS`) and a
write none of its own; `requestBytes`, the Arrow row writes, waits `WRITE_TIMEOUT_MS` (120 s) and sends the write's
`Idempotency-Key`. Each row-writing form holds a `WriteKey` (`#lib/data/write-key.svelte.ts`): one key per batch, kept
while an unanswered (0), conflicting (409) or failed (5xx) write of the same rows is retried, so the catalog applies it
once, and a new one once the write is settled or the rows change; the form's button reads "Try again" while one is held.

**A failure is said in the place of what is missing.** A page, a list or a tree level that could not be read says why and
offers "Try again" (`#lib/ReadFailed.svelte`, its reason from `failedInWords`), so it is never taken for an empty one. What
got no answer is also asked for again by itself, at growing intervals (`#lib/ask-again.ts`); what was refused is not. A
write is worded by `writeFailed` (`#lib/write-failed.ts`) from what the caller knows: the act, who may do it, what may have
happened, and what to say where the name is taken. A write that got no answer (0) or a 5xx may have landed, so it is NOT
CONFIRMED, in the page and in the bell, and never "not applied". A sentence with a name, a link or a time in it is a list of
pieces (`#lib/sentence.ts`) drawn by `#lib/Sentence.svelte`.

**A read that gets no answer leaves the page as it was.** No answer is a status of 0, 401, 429 or 5xx, or a throw. Once a
read has been answered, such a one changes neither `.current` nor `.error`, because "could not be read" in the page's place
would take away what the reader typed, or the dialog that says how a write went. The root layout says that the page may be
out of date and reads again by itself, at growing intervals (`#lib/OutOfDate.svelte`), until the read is answered. So
`.current` is a failure only while nothing has been read. A page shows `.current` itself, never a last good answer or an
awaited copy of its own, which would not follow the next answer. A read made of several requests holds their failures in its
value (`Reach.failed`), or one that got no answer passes for an answer. What may act only on what was read now, such as an
editor whose save writes every row, holds `read().visit()` and waits for an answer of that visit.

**One declaration per door.** A door is read by one `query` in one module, and every page that needs it imports that
one (tables are `fetchTables({ warehouse, namespace, label, q, enough })` in `#lib/data/remote/catalog.api.ts`, over
`GET /management/v1/tables`): a second declaration is a second cache, which a write's refresh does not reach. A reader of
every warehouse gives `enough` and says so when `more` comes back, since the estate's tables have no bound.
`tablesChanged(id)` re-reads each list on which `id` can stand. The e2e mocks answer three tuples and look at twenty tables
a page (`e2e/mock-tables.ts`), so a reader that stops at a first or an empty page fails its spec.

**`#lib/reads.svelte.ts` is the data layer**: `query` (a cached, refreshable read), `query.live` (a cursor that advances),
and `command` (a write), in the browser. Every `*.api.ts` module (`#lib/remote/`, `#lib/data/remote/`, `#lib/admin/remote/`,
`#lib/live/`, `#lib/storage/remote/`) declares its reads and writes with them. A component holds a read in one `$derived`
and its `.current` in another, since a derived does not track the state of a read that it created itself, and holds a live
cursor as `live().current` and `live().error`: a live cursor is no promise, because a template `await` of one held the
page's render batch open until its first value, and Svelte 5.57.3 read state written in that batch as its old value
elsewhere (the sidebar's groups stayed `hidden` on a hard load of `/admin/events`). A `command` is declared with its label
first, `command(label, schema, run)`: a string or a function of the caller's input, naming the action and its object for the
activity log (below). Calling a read with the same arguments returns the SAME instance, so a write's
`read.refreshIfRead(args)` updates every holder. That is why a page shows `.current` and never a copy of an answer: a write
can come from elsewhere, such as the Undo of a drop made on the page before, and the copy would stay as it was. A read
settled within 1 s is reused (a burst deduplicates). A generation fence lets only the latest start write a read's state: a
refresh started while an older read is in flight supersedes it, so the older answer, however late, never overwrites the
newer one or clears `loading` early. The instance caches stay unbounded on purpose, because "same arguments, same instance"
is what a write's refresh relies on. Input is validated against the function's valibot schema, defaults applied, so a
command's body carries its schema's defaults.

**Liveness rides cursors, not timers.** `#lib/live/tick.svelte.ts` wraps the shared `commitFeed`/`controlFeed` streams
of `feeds.api.ts` as `commitTick`/`controlTick`, read through `liveRead` (`#lib/api/live.svelte.ts`), which opens on mount and
treats a cursor's arrival as no change. Data mutations move the commit cursor: `commitFeed` follows the catalog's commit feed forward from the stream's head
(`#lib/api/commit-feed.ts`'s `commitPulse`: the head is a read with no `since` and `limit=1`, each poll reads what lies
after the cursor, a visible commit or a `reset` is one pulse, a head of 0 is asked again and never followed, since
`since=0` reads from the stream's oldest message, and the value is a count of changes of its own, since a reset can hand
back the cursor it held). Home's recent tables and the workbench's Events panel read the newest 500 messages (`RECENT_WINDOW`, the
door's ceiling) and, when none is one the reader may see, say so. Governance mutations (grants, warehouses, tenants) move the control cursor. `controlFeed` is the page's ONE poller of `/management/v1/events`: it
keeps the recent window the events page renders as well as the generation the cursor reads. It parses the page envelope
strictly and each event alone (`readEvent`), so one malformed event is listed as unreadable and the cursor moves on;
a failed poll is yielded as `failure` (status and the catalog's `detail`; 0 unreachable, 502 drift) for the events
page to say, and the feed polls again, ending only on a 403. It polls only while the root layout's `me` is an estate admin (`isEstateAdmin`,
`#lib/estate-admin.ts`, the one rule): the catalog refuses everyone else (`can_observe_events` on the estate root), so
another reader's pages read on mount and after their own writes. A timer is right only when nothing publishes the change (a liveness probe)
or time itself is the change (a countdown).
