# Contributing

See `README.md` at the repo root for the build / test loop.

## Commit style

Conventional commits — see `cliff.toml` for the changelog parsers.

## Tools

`mise.toml` holds the version of every command-line tool, and `mise.lock` the address and the digest of each download, for
Linux and macOS on both processors. `make` installs what is missing and puts these tools first on the PATH of all it runs, and
a script that uses one does the same when you start it by hand. [The quick start](../getting-started/index.md#prerequisites)
says how to have them in your own shell.

To move a version:

1. `bin/mise outdated --bump` lists what is newer. Read the release notes in between.
2. Change the version in `mise.toml`, and run `bin/mise lock`, which writes the new addresses and digests.
3. Run `make lint`. It names each place that gives the same tool or image another version, such as the uv in an image's tag or
   the engine in `dagger.json`.
4. Commit both files with what the new version changes: the page helm-docs writes, for one, is another at another version.

A tool one lane alone runs, such as a scanner, stays an image pinned by digest in `.dagger/`.

## Documentation

The site is `docs/`, and `zensical.toml` holds its menu, which groups the pages by reader: *Use it*, *Run it* and *How it is
built*. A fact stands on one page, and the others link to it. A change to what a person sees or does brings its page, its
diagram and its pictures along, in the same commit:

| You change | You also change |
| --- | --- |
| one of Sjöbod's parts, or a service it stands on | the tables and the drawing in `README.md` § What each part does, which the site's front page includes |
| a program that runs in the cluster | `docs/architecture/index.md` § What runs in the cluster |
| a page of the console | `docs/getting-started/console.md`, and its picture with `make docs-pictures` |
| what a client of the catalog meets | `docs/getting-started/python.md` and `skills/sjobod/SKILL.md`, whose code the tests run, and `docs/API.md` |
| a chart value | its `# --` line in `chart/values.yaml`, then `make chart-docs` |
| a decision | a record in `docs/adr/`, with its row in the index |
| what a slide says or draws | that deck in `docs/slides/`, whose notes name the files it is about |

`make docs` builds the site into `site/` as CI does, and fails on a dead link or a missing picture. To read a page while you
write it: `uvx --with-requirements .github/docs-requirements.txt zensical serve`.

The [presentations](../presentations.md) are Marp decks, `docs/slides/<nn>-<name>.md`. `make slides` builds them into
`site/slides/`, and fails when a slide overflows or holds too much, or a deck names a file that is not there. While you work on one,
`scripts/slides_preview.sh <nn> <directory>` checks and pictures it in a few seconds. The diagrams of deck `<nn>` are drawn by
`docs/slides/diagrams/deck_<nn>.py` with the kit in `svgkit.py`, and no drawing is committed. `docs/slides/PLAN.md` says what each
deck covers, and `.claude/skills/sjobod-presentations/` how a slide is made.

## Adding a UI component

The console's components come from `@ui-kit/core`: a new or changed component is made in the
`ui` repository (its `README.md` and `DESIGN.md`), and reaches
the console when `frontend/console/package.json` pins the commit that carries it.
