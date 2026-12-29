# The domain: its words and its decisions

What to read about Sjöbod before exploring, planning or reviewing, and how to use it. There is one glossary, `CONTEXT.md`
at the root, and one decision log, the numbered records in `docs/adr/`, which also holds the history the comment rule in
`CLAUDE.md` keeps out of code comments. Read the glossary, and the records that touch the area you work in.

## Judge every output by the four facts

Every design, option, spec, row, refactor proposal and review is held to the four facts in `CLAUDE.md`
§ Engineering principles, GitOps first: **GitOps** (the estate is what git declares, and a reconciler re-applying it
converges), **cloud native**, **Lance-namespace/table-idiomatic** (settled from `lance_docs/`) and **zero trust**. Name
the fact each option meets or breaks; an option that breaks one is offered only with that said.

Three questions then test its shape:

- **Which way does it fail?** A failure that already errs safe (a refusal, a 503, nothing written) needs no mechanism
  of its own.
- **Does an override stand in for a default that should change?** Change the default.
- **Does a deferred part decide a door's fields or a record's shape?** Then it is undecided, not deferred, and is
  decided now.

## Words

An issue title, a proposal, a test name and a page use a domain concept's word as `CONTEXT.md` defines it, never a synonym
it lists under _Avoid_. A concept the glossary lacks is either a word this project does not use, or a gap: propose the
term, and write it into `CONTEXT.md` once the owner has settled it. `CONTEXT.md` is a glossary and nothing else: no
implementation, no decision.

## Decisions

A decision that is hard to go back on is recorded in `docs/adr/`, in the format its `README.md` gives. An output that
goes against a record says so in plain words, with the reason to open it again:

> _Contradicts ADR 0230 (records in Postgres), but worth reopening because…_
