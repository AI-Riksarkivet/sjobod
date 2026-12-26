# Writes: the control, the question, the outcome

How long a write is waited for, how one without an answer is sent again under the same key, and how a failed one is worded
stand in `reads.md`, with the same rules for reads.

**A write control renders only where the reader may make it**. A page asks the batch self-view (`POST
/management/v1/access/my-permissions`, at most 1000 pairs and 100 names a call, `#lib/access/my-permissions.ts`'s
`planCalls`) for the (relation, object) pairs it offers, through `#lib/remote/my-permissions.svelte.ts` (verdicts held
for the page's life, each pair asked once, and what a page's components ask in one moment sent together): one object's
with `const gates = gatesFor(() => ({ kind, id }), [...relations])` while the component is set up, then `{#if
gates.may(relation)}`; a list's visible rows with `judge([...])` from an effect and `gateOf(object, relation)` per row.
An unanswered verdict renders no control, and `#lib/OutOfDate.svelte` says so once for the whole page and asks again;
where authorization is off (406) every control is offered. A dropped object is asked about by its `uuid`, because
another object may have its name by now. **A read that the catalog refuses some readers waits for its right too**,
because the catalog records each refusal: `gates.read(relation, () => fetch…(…))` sends it to who holds the right and
answers 403 to anybody else, as the door would. A member, role or grant git declares (`managed_by: git`, or listed by an
object's `access/declared`) is marked with `DeclaredInGit` and offers no write. A verdict tells the reader's rights and
not the object's state: in a deactivated warehouse the catalog refuses every read and write but a revoke, so a page
reads that from the warehouse's record (`status`), offers no write there, and says so in place of "No table … that you
can see" (`#lib/pages/DeactivatedWarehouse.svelte`). `e2e/admin/write-gates.spec.ts` holds the pages to this: a new
write control joins its `PLACES` under the one relation that decides it.

**A write that takes something away asks first, and says what stops working and what stays.** Access, a service or a policy
is asked about with `#lib/ConfirmWrite.svelte` (a warehouse's deactivation, a member, a grant, a maintenance policy): set
its `about` to what the question is about. Every delete waits for the name of what goes, typed (`@ui-kit/core/confirm-by-name`,
ADR 0236), and so do a deregister, clearing a protection, removing old versions, and a change to every row. A
warehouse's bucket is a choice of its own and waits for its own name as well. An option that overrides a refusal (a
warehouse's cascade) is offered only after that refusal. Restoring a version takes nothing away, so it is a plain
question.

**A dialog stays open while its write is out** (`unlessBusy`, `#lib/unless-busy.ts`), so that its answer is shown where the
question was asked. Read what the write is about before the first `await`: browser Back can put another object on the page
before the answer comes, so move the reader on only from the page they asked on (`onThisPage`, `#lib/this-page.ts`).

**The bell is the reader's own activity log** (`#lib/activity.svelte.ts`, ADR 0193), as Lakekeeper's console keeps its
notifications. Every `command` records its outcome: a success, an `ApiResult` failure with its status and `detail`, or
a thrown error (a schema refusal included), which is recorded and re-thrown. Reads record nothing: a read's failure
renders on its own page. The log lives in `sessionStorage` under the signed-in principal, in memory when storage is
unavailable (every access in try/catch), at most 100 entries and none older than 24 h, and `activity.forget()` clears
it at sign-out. Not `localStorage`: the next person on the same browser profile would find it. Nothing in it is read
from or sent to a service. The bell and its list are the design system's `@ui-kit/core/activity-center`, which the root layout puts in the
shell's `headerActions`; `bellEntry` gives it each entry with its outcome and our words for it: 0 and a 5xx are "Not
confirmed", and a success is its mark alone, with "Succeeded" for a screen reader.
