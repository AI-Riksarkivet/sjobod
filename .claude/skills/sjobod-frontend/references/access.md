# Who has access, and how a person is shown

**Access is one row per person**, on a project's, a warehouse's, a namespace's and a table's Access alike
(`#lib/access/ObjectAccess.svelte`, mounted afresh for each object): what each can do, from see to give access, and
through what. An open row says why in a sentence, draws the path and takes back a grant made on the object itself, after
a question that says what they keep. `fetchReach` (`reach.api.ts`) needs two sources, and each answers half:

- **What a person can do** is the object's own `access/list`: OpenFGA's ListUsers over every `can_*`, the holders after
  inheritance with roles expanded. It says nothing of why, and read as a list of grants it would name people who hold nothing here.
  Seeing a project, warehouse or namespace is marked `also_held_beneath` there: whoever has a grant on something inside sees it
  too and is not listed, which one sentence under the list says (`insideWords`).
- **Through what** is read off the stored tuples: each level's `access/graph` (the object, its namespaces, its warehouse, and
  its project from `GET /management/v1/warehouses/{id}`) and the members of every role they name. `ways.ts` turns them into reasons
  by repeating what `model.fga` lets each relation give and what flows down, so **a change to `model.fga` is a change to `ways.ts`
  and `ways.test.ts`**. A person whom the list names and no grant explains keeps the row, which says so. The sentences are in
  `way-words.ts`, tested beside it, and never say more than the reads tell: what the reader may not see is named as a gap.

`fetchReach` asks the reader's rights on the object and on everything above it first, in one request, and sends only the reads
those allow.

A level or a role the reader may not read is a line above the list ("Not visible to you: …"), never read as nobody. The page
calls a level by its noun (`rungNoun`) and a right by what it lets a person do (`way-words.ts`). The stored relation names and the
catalog's own actions stand behind one fold (`#lib/Fold.svelte`), `StoredGrants.svelte`. The grants made on what is inside a
warehouse or a namespace have a fold of their own, "Access to what is in it" (`GrantsInside.svelte`: a dropped object's among them,
taken back with the entry's `?uuid=`). `GiveAccess.svelte` offers the levels of `rungs.ts` that
the object's `my-permissions` lets the reader give. A refused write is worded by `notDone` (`levels.ts`). A grant's `since` is a
day with the whole moment in its title (`Since.svelte`), as on every list of direct grants.

**A person is picked, never typed as a tuple**, in the console's ONE person picker (`#lib/people/PrincipalField.svelte`): the
project's roles and members as the catalog names them (`#lib/remote/people.api.ts`), the principal directory
(`principals/search`) where the page says the reader may grant, and whatever is typed offered as itself ("Use …"), so a pasted key
always works; a refused members or roles read says so in one line. The console's word for what is pasted is "key". `roles={false}` leaves the roles out, for what the catalog gives to none.

**A principal is shown by its name, with its key behind a copy control** (`#lib/access/identity`'s `Subject`, used
wherever the console shows one, the bell included through its `about` snippet). A stored subject is first
read as its principal key (`#lib/access/principal.ts`'s `principalKey`: `user:` dropped and the id percent-decoded, a
userset as written), the form every access door takes back and what the copy control writes. A machine's name is read off
its key with no lookup (`kubernetes~system:serviceaccount:<ns>:<name>` is `<name>`, `<idp>-client~<client>` is
`<client>`; `#lib/access/principal-names.ts`); a person's is what the catalog's `POST /management/v1/principals/names`
answers the reader, every key a page renders batched into calls of at most 100, each key asked once and held for the
page's life (`#lib/remote/principal-names.svelte.ts`); a person without a display name is shown by their email, and one with
neither, a failed call and anything that is no key by the key. A name authorizes nothing. Who made a commit is
`writerLabel(commit)` in the same module, which for a write under a permit says "<account> for <person>, under a permit". A list that scans by row (the events feed) passes `truncate`, one line cut with an
ellipsis, the whole key in its title.
