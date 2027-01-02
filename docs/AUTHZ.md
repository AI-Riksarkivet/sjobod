# Who can see and do what in the console

The console reads three identity facts from `GET /management/v1/me` (through its `#lib/api`), each derived from FGA by
the catalog:

| Fact                         | Type                       | Means                                                                 |
| ---------------------------- | -------------------------- | --------------------------------------------------------------------- |
| `estate_admin`               | `boolean`                  | `can_administer_estate` on the FGA root object: the estate owner. A lineage answer asks it too, to show a table that has ended ([LINEAGE.md](LINEAGE.md)). |
| `can_create_project`         | `boolean`                  | The caller may create a project (ADR 0143).                            |
| `projects[].role`            | `'admin' \| 'member'`      | Per-project membership, one row per project the caller is a member of.       |

A lookup OpenFGA does not answer within the request's budget is answered as granting nothing (`false`, no project)
and named in `unanswered` (`estate_admin`, `can_create_project`, `admin_projects`, `member_projects`), so a page says
"could not be read" rather than "you belong to no project". The project listing marks the same gap on each project
whose `admins` it could not read (`admins_unanswered`).

The same answer carries two facts about the catalog rather than the caller: `catalog_version` and `read_only`
([API.md](API.md)).

The console invents no role of its own: anything finer (can this user drop THIS table, grant on THIS namespace) is an FGA
check the catalog makes, asked ahead of a control at `POST /management/v1/access/my-permissions` and again on the call
itself. The frontend never decides authorization: it decides **disclosure**.

## The three layers, and what each one is for

1. **Information architecture** — the sidebar, the console's one navigation, renders no link to a surface
   the identity cannot use: such a row is shown disabled with the denial's wording and hands out none of its
   children. `estate_admin` is the only fact it reads (`frontend/console/src/lib/nav.ts`). This is courtesy,
   not security.
2. **The route guard** — the console's `/admin` and `/settings` layouts read `/management/v1/me` in the browser and show a
   `403` page to a non-`estate_admin` before any admin component renders. Fail-closed on every ambiguity: no
   token, a 401/403, a timeout, an unreachable catalog, or a `/management/v1/me` response that drifted from the
   contract all land in the same branch as "not an admin". The console has no server of its own, so this guard runs
   in the browser and is **disclosure, not authorization**: a person who edits the page can render the admin views,
   and every call those views make is still refused by the catalog.
3. **The backend** — every read and write is a browser call to the catalog with the signed-in
   person's bearer, and each runs the real FGA check against that bearer. **This is the only layer that cannot be
   bypassed**, and it is the one that actually authorizes.

A [lock](LOCKS.md) refuses the rows of a table to everybody it does not let in, its owner and the estate admin included,
whatever grants they hold.

## What the console holds

The console is a single-page app with no backend of its own:

- **One credential, the person's own.** The browser signs in to the platform's issuer (Dex in development) with
  OIDC and PKCE on the lakehouse's own public client (`console.oidc.clientId`, `sjobod-console` by default; the
  development Dex declares it under its `console` value, `deploy/fixtures/dex/chart/values.yaml`) and attaches that person's access token to every call. The development Dex binds every authorization code to an S256
  challenge (`oauth2.pkce.enforce`), and its own sign-in client `sjobod-web` is confidential, with no redirect, so no
  browser signs in through it. There is no service credential anywhere in the console, so no anonymous or signed-out
  read reaches a door with anyone's authority.
- **Sign-out ends the issuer's session where the issuer offers it.** When discovery advertises an
  `end_session_endpoint`, the console redirects there with the held id token as `id_token_hint`, which also drops the
  user; otherwise it drops the user and sends the next sign-in with `prompt=login`, so an issuer that keeps a session
  authenticates the person again rather than reusing it (`logout` in `frontend/console/src/lib/auth.svelte.ts`). The
  dev Dex keeps a session and advertises the endpoint: Dex v2.46.1 does both, and reads `prompt`, only with its sessions
  flag on (`DEX_SESSIONS_ENABLED`, off by default), which the fixture sets.
- **Tokens live in memory.** Nothing is written to `localStorage` or a cookie; only the transient PKCE state survives
  the sign-in redirect. A reload signs in again through the issuer, at once where it keeps a session, as the dev Dex
  does. A strict Content Security Policy, set by the console's own server, limits where the page may load code from and
  connect to.
- **Same origin, no CORS.** The product chart's HTTPRoute `sjobod-console` sends `/` to the console's server on the
  platform's Gateway, beside the lakehouse's `/api/*` routes, so the page and the APIs share one origin.
- **The bell holds only the person's own writes.** Each write the console sends records its success or failure in an
  activity log kept in the tab's `sessionStorage` under the signed-in principal, at most 100 entries and none older than
  24 h, and cleared at sign-out. It is not `localStorage`, where the next person on the same browser profile would find
  it. Nothing in it comes from a server, so it discloses nothing the person's own calls did not answer.
- **Signed-out page loads start the sign-in.** A call answered `401` exchanges the refresh token for a new access token;
  where that fails the session has ended, and the console says so over the page and offers the sign-in, so nobody is
  redirected away from a draft (`frontend/console/src/lib/auth.svelte.ts`).

## Per surface

| Surface               | Anonymous (auth on)      | Signed in, no estate_admin                                     | estate_admin                     |
| --------------------- | ------------------------ | -------------------------------------------------------------- | -------------------------------- |
| `/`, `/projects`      | Sent to sign in.         | Home (what needs attention, recent tables) and the project picker, one entry per project the caller reaches. | Same, plus every project.        |
| `/projects/{project}/…` | Sent to sign in.       | The project's warehouses, namespaces, tables, members, roles and access. Every read and write is FGA-checked per object by the catalog. `/estate/…` shows the same pages for the warehouse no project owns. | Same; FGA still decides per object. |
| `/admin/…`, `/settings/…` | Sent to sign in.     | **403 page from the route guard.** The nav entries are disabled; every estate-admin call is refused by the catalog. | Full access.                     |

## Permits

A person lets a machine account act for them, on objects they name and for at most a day.
[Give an agent access](getting-started/agents.md) says what a permit is, how to give, send and end one, and what each rung
allows; [API.md](API.md#catalog-service) lists the doors that take one and every answer. These are the rules underneath
([ADR 0244](adr/0244-an-account-can-be-held-to-act-only-under-a-permit.md)).

**Who can give one.** Only a person, who must hold each rung they give; if one is refused, no permit is made. A machine
account can make none, so it cannot pass its permit on. A person may have at most 1,000 permits standing at one time, and one
account at most 10,000, from everybody together; past that none is made until one ends or runs out. Where an issuer's client
tokens carry neither `sub` equal to `client_id` nor the claim `auth.oidc.clientMarker` names, its clients are read as people,
who escape `auth.permitOnly` and can make permits, so set `clientMarker` for such an issuer.

**What a request under one may do.** The permit, the account's own grants and the person's are all judged at each request. An
account that is not in `auth.permitOnly` and presents one is held to it for that request.

- **Lists show what the permit covers**, where the account and the person may see it too. The warehouse and the namespaces
  above it are listed as well, as they are to anybody who may see only that object. An answer does not say that anything was
  left out. A page token works only under the permit it was made under.
- **Ask what the permit allows** at `POST /management/v1/table/{id}/access/my-permissions`, or the same for a namespace. An
  action is true only where the permit, the account and the person all allow it.
- **A storage credential only reads**, also where the permit says `writer`, and lasts at most 15 minutes. With less than that
  left of the permit, the account is given none. Ending a permit does not take back a credential already given. A
  clone's rows are read through the catalog, as without a permit: a credential for it would open its source as well, so nobody
  is given one.
- **A query that is running when the permit ends runs on.** The permit is judged once, before the rows are read. The answer
  begins within five minutes, unless the installation sets another limit, and may then take as long as it takes to send.
- **A request is judged when its body has arrived**, by the permit and by what the person and the account may do then. Where
  the permit ends while the body arrives, nothing is read or written. A write may then wait for other writes to the table, and
  one whose permit ends meanwhile writes nothing either. Access that the person or the account loses while it waits no longer
  stops it.
- **A table the write says it read** (`x-sjobod-inputs`) must be one that the permit, the account and the person may all read. Where
  it is under a lock that the table written to is not under, the account and the person must both manage that lock.
- **What the request claims in `x-lance-originator` is ignored**: the history names the person who gave the permit.

**What a refusal tells.** If the permit does not cover the object, or the account or the person may not see it, the account is
answered as for an object that does not exist. It is not told which of the three it was; the audit trail says so. For an
object the permit does not itself name, OpenFGA is asked the same questions too, so the time taken and an outage tell no more.
For one it names they can tell whether the object still exists: the account was given that object by name. A permit that no
longer stands is a 403 whose `permit_state` says `ended` or `expired`. Another account's permit is a 403 in the same words as
an id that no permit has.

**Who ends one.** The person; whoever administers the project of an object in it, which ends the whole permit; the estate
admin; and the offboarding of the person or the account, which ends at once every permit the one gave or the other was given.
Ending it again changes nothing. An ended permit never works again, also when somebody is granted access anew.

**What stays after an offboarding.** The person's key stays in the provenance of each write made by them or under a permit of
theirs (`author`, and `person` beside the account), in the versions themselves and in the audit trail, because the history
says who answered for the data. Their name and email are removed from the directory, so the key is shown without them.

**Who sees one.** A person sees their own. Whoever administers a project sees the permits that cover an object in it
(`GET /management/v1/permits?project=<id>`): who gave it, to which account and until when, but of the objects only those in
projects they administer, and how many more there are. The estate admin sees all (`?everyone=true`). Anybody else is told
there is no such permit, and a machine account sees none, not even its own.

**When an object changes.** A permit covers the object, not its name. After a rename or a move it covers the same table, and a
new table under the old name is not covered. The list goes on showing the name from when the permit was made, also after the
object is dropped. A permit is listed for at least 90 days after its end; who made and ended it stays in the audit trail.

## Known and deliberate

- **Who creates something for good owns it; who may create for a time does not.** A person becomes the owner of a table or
  namespace they create when they hold the right to create it without a time limit, and so for a register both rights it
  asks. With a grant that ends, their own or a role's, nobody is made its owner: the owners above it own it, as for what a
  machine creates, and the creator has on it only what the grant gives through the namespace, until it ends. Someone who
  may only create (`creator`) can then not read or write the table they made.
- **A destructive control renders only on the caller's own allowed verdict.** A page asks the catalog what the caller may
  do to the objects it shows (`POST /management/v1/access/my-permissions`), and drop, rename, deregister, protection and
  the label controls render only where the answer allows them; a verdict that did not come offers none and says so
  (`frontend/console/src/lib/remote/my-permissions.svelte.ts`).
- **`projects[].role` drives display only.** The gallery and the projects list label a membership
  `admin` or `member`; nothing in the UI gates on it. Per-project authorization is FGA's, per request.
- **Auth-off stacks are fully open** by construction — no OIDC env means no identities, and the
  backend answers `estate_admin: true` for dev parity.
