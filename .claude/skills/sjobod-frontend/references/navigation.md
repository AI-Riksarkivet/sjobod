# Navigation: the sidebar and the warehouse tree

**One navigation, the sidebar, on every page** (ADR 0236). At its top a project switcher
(`#lib/sidebar/ProjectSwitcher.svelte`, the shell's `sidebarHeader`): the product's icon, the open project, and the projects the reader
reaches to move to, each a link, and "All projects". The reachable projects are ONE answer, `readReachable(me)` in
`#lib/projects.ts` (the projects listing, which names every project that holds something the reader may see, and their
memberships), which `/`, the picker (`galleryOf`) and the switcher all read: a listing still out is
`pending`, and one that failed is in `failed` with its reason in words (`failedInWords`) and said where the list is
shown, with a retry, never read as empty. A reader who is no member of the project (`seesAsMember`, `#lib/catalog.ts`) opens it
all the same, and its Overview says that they see only what they were given (ADR 0240). Which project is open is the URL alone (`page.params.project`): nothing is kept in a
cookie or storage. `consoleSidebar(me, project, …)` in `#lib/nav.ts` builds the rows: with a project open (none for one that answers 403 or 404), its Overview,
Warehouses, Members, Roles, Access, Locks (for a member and for a lock manager, whom the root layout asks `can_define_lock` about) and Activity;
then an Estate group (Users & roles, Events, and a row for each warehouse the root listing names
and the registry does not, the estate's own, `/estate/warehouses/<id>`, while something lies in it); and Workbench pinned at the foot. The console's shell
(`#lib/shell`) renders it (`app-sidebar`, `page-nav`) inside one `<nav aria-label="Pages">`, the switcher above it. The
top bar holds only the sidebar's toggle, the breadcrumb (the route's own path, `pathCrumbs`, named and linked by
`AppShell`'s `pages`; a group such as Estate is plain text), Jump to a table (`#lib/search/TablePalette.svelte`, the
design system's command palette through `AppShell`'s `headerActions`, also on ⌘K / Ctrl+K: it searches the catalog's
`GET /management/v1/tables?q=` once typing settles and each row is a link to the table's page under the open project, and more than 20 matches are said),
the bell and the account menu, which also links the pages about the signed-in person themselves (`OWN` in `#lib/nav.ts`, My
permits): they are no project's and not the estate's, so the sidebar has no row for them. A row the caller may not
open (the Estate rows for anyone but an estate admin) renders DISABLED
with a plain-words reason ("Only estate admins can open this.", or the sign-in reason when `me` is unresolved), printed
once under its group and set as each row's `aria-describedby`, so a keyboard reaches it too (the icon rail's
tooltip carries it as well), and drops its children, so a disabled row hands out no link. A group the reader closed holds
their choice, and marks its heading while it holds the current page.

**The warehouse tree stands in a column between the menu and the page** (ADR 0236), on every page `inCatalog(routeId)`
(`#lib/catalog-trail.ts`) names: the three lists and each warehouse's, namespace's and table's page, the estate's own
included. The tree is `#lib/sidebar/WarehouseTree.svelte` on the design system's `FileTree`: the project's warehouses from
its record (on an `/estate` page, the one warehouse the page lies in), each opening into its namespaces and a namespace into
its own namespaces and tables. A level is read when it opens, and not again because another row or the open project changed.
Each row is a link to its object's page (an ARIA treeitem: arrows move and open, the chevron opens without following); with
`onpick` the tree picks a row in its place, as the dialog that places a lock does. The
row of the page on screen is selected and brought into view; the levels above it open by themselves, and so does a lone
warehouse. A row's id is its kind and catalog id (`#lib/sidebar/tree.ts`). What is open is kept in the root layout, so it
survives a page without the tree: arriving at an object's page opens the levels above its row, and they stay open on the
pages after it until the reader closes them (`afterNavigate`). A write that changes what a level lists re-reads it in its
own flight: `tablesChanged`, `namespacesChanged` and `warehousesChanged` in the commands' modules call
`read.refreshIfRead(args)` (`#lib/reads.svelte.ts`), which re-reads the instance those arguments name only if something read
it, so a level nobody opened costs nothing.

The column is the shell's (`AppShell`'s `pane`, `#lib/shell/side-pane.svelte`), its width and whether it is open are kept in
`localStorage` (`side-pane-state.svelte.ts`), and the page beside it is never mounted again when either changes. That is why it is
not the design system's `ResizableSplit`, which has no hidden state and keeps a share of the room, so the column would change
width with the window. A window too small for the width the reader set draws the column narrower and keeps the width. Below 1440
px the menu shows icons while the column is open, until the reader opens the menu themselves. Where the menu is a sheet there is
no column: a project's tree stands beneath its Warehouses row (the row's `below` snippet), inside its `li`, and the estate's own
pages have none.
