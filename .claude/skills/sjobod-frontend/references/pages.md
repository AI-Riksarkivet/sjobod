# Pages: names, lists, settings, times

**One name per page.** A page opens with `#lib/PageHead.svelte` (its icon, `h1`, state and actions, and a line on what
it is for); a table's and a namespace's open with their path (`#lib/data/ObjectHead.svelte`). Each kind of thing has one
icon wherever it is drawn (`#lib/kind-icons.ts`). A page's sidebar row, breadcrumb crumb, `h1` and `<title>` say the
same name (`#lib/nav.ts`'s `PAGE_NAMES` feeds the crumbs outside a project, `GROUP_NAMES` the plain crumbs of `/admin`,
`/estate` and `/settings`, "Estate"), and a longer description is the subtitle under the `h1`. A project's Overview is
the exception the sidebar forces: its row says "Overview" while its crumb, `h1` and title name the project. Every
`<title>` is that name followed by ` · Sjöbod` (`Events · Sjöbod`); Home's is `Sjöbod` alone. A catalog object is named
by its PATH, never by its `$` identifier (`#lib/catalog-trail.ts`, ADR 0210): `catalogPath('acme$bronze$t')` is `acme ›
bronze › t`, which is its `h1` (`#lib/data/ObjectHead.svelte`), its title before its collection (`acme › bronze › t ·
tables · Sjöbod`), while a child listed on its parent's page shows its own segment, and a list cell says its thing once:
the Tables list's table column is the table's own name beside a namespace column holding the path, and the Namespaces
list's namespace column is the path inside the warehouse beside a warehouse column (search and sort still read the full
id). The `$` id appears only where it is something to copy: beneath the `h1` with a `CopyButton`
(`@ui-kit/core/copy-button`), in the connect snippets, and in a door's URL. A catalog object's breadcrumb is its path
too: the root layout passes `catalogTrail(route.id, params)` as `AppShell`'s `trail`, so a table's crumbs are project ›
warehouse › namespace(s) › table, each ancestor linking to its page under the project (a project's Access and Activity
are project › Access, project › Activity; what lies in the estate's own warehouse opens with a plain "Estate"), and
every other route's crumbs are its URL's. An error page has its own: `+error.svelte` sets `<title>` and one `h1` from
the error's `title` (`App.Error`; `requireEstateAdmin` gives "You don’t have access to <area>") or the status in words,
with the code small beneath. An address no other route matches is `routes/[...missing]`, a 404 that names the address
and links home; without that route the sign-in's `goto` back to such an address would reject, and a completed sign-in
look failed. The breadcrumb is the only trail: a detail page draws no second one. A 403 on one object's read is the
catalog keeping existence to itself, so its page says "No <kind> <name> that you can see: it does not exist, or you hold
no grant on it", never that the reader lacks access, and describes nothing of it (no count, no tabs); a 404 reads the
same, so the wording never tells a missing object from a hidden one. The workbench names itself with a visually hidden
`h1` (the dock is what it draws), and a list drawn in a workbench panel heads itself with an `h2`, visually hidden where
the tab above says the same (`frame="panel"`). A page says things in plain words, never in the terms only the catalog's
own code uses ("rung", "door", "registry record", "links to follow").

**A catalog object's page is under the project that holds it** (ADR 0236). The project is the one the object's warehouse
record names (every id opens with its warehouse, ADR 0206), so `#lib/pages/ScopeCheck.svelte` reads `GET
/management/v1/warehouses/{id}` and, when it names another project than the URL (or none: the root listing names the
warehouse and the registry holds no record, the estate's own), replaces the address with the object's page where it is,
keeping the query; a warehouse the reader cannot read leaves the page where it is. A link into another project is
therefore built under the current one and lands right.

**A project's page draws what it holds through `#lib/pages/ProjectGate.svelte`**, which reads the project and hands it to its
children. A later read that gets no answer changes nothing on the page, since it may hold what the reader has typed; only a 403 or
a 404 takes the children away.

**Every list is made of the same parts** (`#lib/list`): `ListView` keeps the search, the sort, the page and each filter's picks
in the address (`?q=`, `?sort=`, `?page=`, `?label=`), replaced and not pushed, so a link and Back bring the list back
(in memory in the workbench, whose panels share one address); `listTable` drives core's `DataTable` from it, 25 rows a page;
`ListBar` holds the search, the filters and the count ("3 of 13 tables"); `FilterMenu` is every filter behind one button, with a
chip for each pick (two picks of one filter widen it, two filters narrow each other); `fadeEdges` fades the side a wide table goes on
past. A click on a row opens the object's page, and no row has a write. `TablesTable.svelte` is the table of tables, on the
Tables list and on a namespace's Overview.

**Settings is one menu at the right of a page's head** (`#lib/settings/SettingsMenu.svelte`): each item opens a side panel, the one
that takes something away stands last and apart, an item the reader may not use is not offered, and without one there is no button. A form
in a panel calls `formInPanel({ typed, busy })` (`open-forms.ts`), and the panel then asks "Leave without saving?" before it closes on
something typed and stays while a write is out. A table's, a namespace's and a warehouse's protection is one switch
(`ProtectedSwitch.svelte` over `ProtectionOf`), and what is protected cannot be dropped or deleted until its name is typed to clear it.

**A project's lists are its own.** The Warehouses, Namespaces and Tables pages (`WarehouseRegistry`,
`NamespaceRegistry`, `TableRegistry`, each given `project`, the last two its `warehouses` from the project's record) show
this project's rows. Every namespace and table id begins with its warehouse (ADR 0206), so a project's tables are those
of its warehouses, one read each (`fetchTables({ warehouse })`, joined by `joinTables`, `#lib/data/warehouse-lists.ts`).
A table whose own protection is on is marked Protected (`protected` in the listing; its namespace's or warehouse's protection is not told there). The workbench's Tables panel (`TableRegistry project={null}`) lists the first 100 tables the reader may see, each with
its project beside it (`projectOf` over `ProjectIndexRead`) and a link that puts it on the bench, says when there may be more, and sends
its search text and label to the catalog. There is no project filter and no `?project=`.

**A project or warehouse git declares shows "Declared in git"** (`#lib/data/DeclaredInGit.svelte`, `declaredInGit`
reading `managed_by === 'git'` on the read): the catalog refuses its lifecycle doors (deactivate, activate, protection,
delete) with 403, so a declared warehouse's page has no Settings, and the project page keeps a declared project's delete
on screen but disabled, with `DECLARED_IN_GIT_REASON` as its description, rather than offer what will be refused.

**Every page in the sidebar works** (ADR 0210). A view that needs what no Gateway route serves a browser (the platform's
telemetry store for an audit trail, the NATS monitor for streams, a stores-by-class registry no door keeps) has no page:
a page that can only say it cannot work is not offered. The e2e mocks serve only doors that exist, and answer no more
than the catalog does: an unseeded `contract/describe` answers `contract: null` (`e2e/mock-contracts.ts`), as for a table
holding none, and a table's `describe` holds its schema and version only where the request asks for
`load_detailed_metadata` (`e2e/admin/mock-catalog.ts`).

**A moment in a sentence, in a table's versions and in a trash list is `#lib/Moment.svelte`**: `22 Dec, 03:14` in the
reader's time zone, with the year where it is not this one, and the whole moment in its title. Under a heading that says
the day (Events, Activity) it is `<Moment at clock />`: `14:03`; the bell's times are the design system's, in the
browser's locale. The lists of tables, warehouses and commits print
it whole, `YYYY-MM-DD HH:mm:ss UTC+01:00` (`@ui-kit/core/utils`' `formatZoned`).

**What happened is one list, `#lib/changes/`**, on Events, a project's Activity and the Overview's newest five lines.
`change.ts` turns a governance event (`changeOf`) or a project's commit (`changeOfCommit`) into a `Change`. Its `WORDINGS`
is typed by the generated `ControlAction`, so a new action of the catalog fails `bun run check` until it has its words.
`settled` (`list.ts`) leaves out what only follows from another change in the list (a grant with a `reason`, the commit of a
create), and `linesOf` joins one person's repeats. `ChangeList.svelte` draws the chart, the filters (`?kind=`, `?q=`, `?at=`)
and the days. A project's writes come from `GET /management/v1/projects/{project}/commits`, page by page
(`project-changes.svelte.ts`).
