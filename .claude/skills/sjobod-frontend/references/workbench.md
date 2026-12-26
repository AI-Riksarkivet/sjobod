# The workbench: `@ui-kit/core/dock`

`/workbench` draws its panels in the design system's `Dock` (ADR 0200, ADR 0223), over **horizon-layout** (pinned exactly in
the console's `package.json`, within the design system's peer range): the library closes, opens, maximizes, pops out and docks
back where a panel stood, and has keyboard control built in (the tab list takes arrows, Shift/Ctrl/Alt moves and splits; the
resizer is a focusable `separator`). Its tab list points at the active tab with `aria-activedescendant` and owns its tabs by
`aria-owns`, so the tabs are not the list's DOM descendants (`e2e/workbench/dock.spec.ts` reads the owned ids). The page
(`routes/workbench/+page.svelte`) binds one `Arranged`, names each panel, and passes `onfollow`, so that the page follows a link
clicked in a panel's own window. `#lib/dock` holds what is the console's: the panel ids and the first layout (`panels.ts`), what
the panels show (`panels/`), what they share (`bench.svelte.ts`), and the named views and their store.

Five panels: `RowsPanel`, `VersionsPanel` and `LineagePanel` draw the table page's own components for the table in `?table=`
(`TablePanel.svelte` reads it; `?version=` chosen in Versions is what Rows shows), and are the first layout; closed at first are
`EventsPanel` (the catalog's commit feed through the workbench's one `EventFeed`, `#lib/dock/bench.svelte.ts`, in the lines of a
project's Activity: `changeOfFeed`, `ChangeLine`) and `TablesPanel`
(the very registry a project's Tables page renders, the first tables of every project). A panel RENDERS THE PAGE'S COMPONENT: it
is not a smaller re-implementation. A new panel is an id in `PANEL_IDS` and its entry in the page's `PANELS`.

**Four invariants.** Break any and the dock is wrong:

1. **A panel holds nothing in component state that must survive a remount.** The library renders only the active tab
   of a group, and remounts a panel when it is moved, maximized or popped out. Data lives in a module
   (`bench.svelte.ts`) or a shared read instance (`TableRegistry` seeds from its reads' `.current`); scroll position,
   search text and sort order reset, and that is accepted. `e2e/workbench/dock.spec.ts` pins it with reads that stop
   answering.
2. **A panel reads no context.** A popout mounts the panel in another window, outside the page's component tree, with
   the page's stylesheets copied in; horizon-layout mirrors the page's `<html>` class, `data-theme` and inline custom
   properties onto that window, so the theme, mode and accent follow. A bits-ui overlay portals to the page's document unless the panel
   sets another: `TablePanel` gives a layer in its own window through `BitsConfig`. Bits UI gives the focus back in the
   page's own window alone, so an overlay whose focus must come back names its own `onCloseAutoFocus`.
3. **The arrangement is one value.** The page binds one `Arranged`; what is stored, or saved as a view, is `homeOf` of it, a
   popped-out panel docked where it stood. A stored layout is read with the library's `readStoredLayout` against `PANEL_IDS`.
   Its three outcomes are `ok` / `absent` / **`unreadable`**, which shows the default with a notice and refuses every
   save (the library's `LayoutAutosave`, `views.svelte.ts`) until the person presses Reset layout, so nothing is written over a layout
   that exists and could not be read. Where layouts and named views are kept is decided in `#lib/dock/store.ts` alone:
   this browser's `localStorage`, one key per person (`sjobod-workbench:` and the SHA-256 of the principal's id), holding
   the layout, the views and the last table's id and nothing else; memory where storage is refused, said in one line. Sign-out keeps them
   (a preference), unlike the activity log.
4. **The dock's stylesheets load with the app.** `app.css` imports `horizon-layout/horizon-layout.css` and the
   design system's `--hl-*` → token mapping (`@ui-kit/core/styles/horizon-layout.css`) under `layer(base)`, so a popout copies them when it opens. A dock's
   parent must be a SIZED flex item (`flex: 1 1 0`, `min-height: 0`), or the split has no height to divide.
