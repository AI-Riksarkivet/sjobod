# Forms for a mechanism, and how the kit draws them

`docs/slides/diagrams/svgkit.py` holds the shapes; its docstrings are the reference for their arguments. `s` is a `Scene`, 1160 wide
and as high as you say (380 to 490 fits under a title of one line). Every shape returns a `Spot` with `left`, `right`, `top`,
`bottom` and `centre`, which arrows are drawn between.

- [The vocabulary](#the-vocabulary)
- [The thing itself](#the-thing-itself)
- [A map](#a-map)
- [Frames](#frames)
- [A race](#a-race)
- [A time axis](#a-time-axis)
- [States](#states)
- [Before and after](#before-and-after)
- [Doors](#doors)
- [A call sequence](#a-call-sequence)
- [Bars](#bars)
- [Code](#code)
- [A picture of the console](#a-picture-of-the-console)
- [Shapes that stand in one deck](#shapes-that-stand-in-one-deck)
- [What goes wrong](#what-goes-wrong)

## The vocabulary

One thing, one look, in all thirteen decks. A listener learns it once.

| Thing | Drawn as | Call |
| --- | --- | --- |
| A version, a manifest, any file | a sheet, its number on it | `s.page(x, y, 100, 122, "5", size=34)` |
| The object store | an open bucket with the sheets in it | `s.bucket(x, y, w, h)` |
| Rows | a small table with real values | `s.table(x, y, widths, rows, tones={2: "lit"})` |
| The database | a disk | `s.disk(x, y, w, h, "Postgres")` |
| An event | an envelope | `s.envelope(x, y)` |
| The catalog | a filled box with a door | `s.box(..., "catalog", icon="door-open", tone="full")` |
| Another program | a box, with an icon if it helps | `s.box(..., "maintenance", icon="brush-cleaning")` |
| A person | a round portrait | `s.person(x, y, "Alice")` |
| Somebody's job | the same, with a workflow icon | `s.person(x, y, "your job", icon="workflow")` |
| A role | a box with people on it | `s.box(..., "editors", icon="users")` |
| A grant | an arrow from who to what, with the relation's name on it | `s.arrow([bob.right, table.left], "can_read_data")` |
| The identity provider | a box with a round key | `s.box(..., "issuer", icon="key-round")` |
| A token | a sheet with its fields on it | `s.page(...)` and `s.code(...)` |
| A credential, a login | the same key, on a box or a pill of its own | `icon="key-round"` |
| A row that was deleted | the row, struck out | `s.table(..., tones={2: "gone"})` |
| A project, a namespace, a pod, a network | a pale area around what is in it | `s.zone(x, y, w, h, "research$silver")` |
| A state, a value, a setting | a pill | `s.pill(x, y, "owed")` |
| Yes, no | a check, a cross, on the corner of what they judge | `s.check(x, y)`, `s.cross(x, y)` |

The people and the tables are always the same ones too: `docs/slides/PLAN.md` § The style names them. Bob is blue only beside Alice, and
`plain` or `lit` in a picture of their own.

## The thing itself

The strongest form when the claim is about what something is or where it lies. Draw a few real instances (four files, three rows), not
the general case, and light the one the title is about. Leave room where the next will come: an empty, `gone` sheet says "not yet" without
a word.

Nesting says "belongs to" better than a tree with lines, up to three levels.

## A map

For who talks to whom, once per deck and near its start. At most five parts. It reads from left to right, and the listener's own part is
at the left. An arrow means one thing in the whole picture (a request, or data, or trust), and its label is what goes along it, not
the verb "calls".

If a sixth part wants in, it is another level: a map of the system and a map inside one service are two slides.

A map that comes back later in the deck is one function with its positions fixed, called with what is lit now (`_map` in `deck_01.py`,
`_graph` in `deck_06.py`). The listener then sees where they are, instead of reading a new map.

## Frames

The same function called with `step`, written by `film(out, "05-race", 4, _race)`, shown on consecutive slides.

- One change per frame. What earlier frames showed turns `faint`, or stays as it is.
- Nothing else moves: compute every position once, above the first `if step`.
- Two to four frames. A fifth means that two claims are in one film.
- Each frame's title says what happened, so the titles read as the story.

## A race

Two actors, `lit` and `other`, at the top; the thing they both want in the middle, `gone`; what is there already in `faint`. Frames: both
reach for it, one has it and the other a cross, what the loser does, how it ends. `_race` in `deck_05.py` is the pattern.

Draw what each believes, not only what is: the sheet marked `5` in both hands is why the race happens at all.

## A time axis

For "what if it dies here", and for periods, deadlines and overlaps. `s.axis(y, {90: "judged", 580: "committed"}, lit=580)`. The deciding moment is
lit; a crash is a cross on the line; who repairs it stands above, with an arrow to the stretch it watches. Say in the notes whether the
distances are to scale, and make them so where the length is the claim.

For overlaps, a box per actor on its own level, its left and right edge being its start and end. An arrow or an axis lies behind every shape and
in front of none, and a line that meets a name is refused: draw it in two pieces, on either side of the name.

## States

Pills with the values as they are stored. The normal way runs along one level line, ending in a `full` pill. Exits go down. Label an arrow with what
causes the step, in two or three words. If it has more than six states, show the normal way first and one exit per frame.

## Before and after

Two rows (or two panels) drawn alike, the same things at the same places, and only the difference lit. Good for a compaction, a migration, a
rename, a diff, and for "without it / with it". For the second kind, draw the failure as it is felt: ten crosses in a row say more than
"starvation".

## Doors

For authorization: the same request twice. Alice passes every door, with checks; Bob stops at the first with a cross and its real answer
(`403 can_write_data required`), and what lies behind stays `faint`. Two frames.

## A call sequence

`calls([("browser", "globe"), ...], [(0, 1, "GET /config.json", "plain"), ...])`, at most seven steps and four or five actors. Only when who asks whom
in which order is the claim, as when a token changes hands. Otherwise it is the form with the most words and the least to look at: a map with
numbers, or frames, says it better.

## Bars

`bars([("Alice, with a run", 3, "3"), ...], lit=(0, 1))`. Lengths are read more truly than areas or angles, so no pies, no bubbles. They start at zero. The value stands
at the end of its bar, so there is no axis and no grid. Sort by size unless the order means something. The title says what to see
in them; what was measured, where and when stands in the notes.

Two numbers are not a chart. Write them large, or draw them as counts of something.

## Code

When the line itself is the claim. In a drawing, `s.code(x, y, lines, lit=[1])` beside the thing it acts on. On a slide of its own:

```html
<pre><code>dataset = lance.dataset(uri)
<b>lance.LanceDataset.commit(dataset, planned)</b>
</code></pre>
```

Lines in `<b>` are dark on a tint, the rest grey. Shorten without changing what it says, and put `…` where something is left out. Nothing else goes on
that slide, and the theme puts the code in its middle. One or two such slides in a deck are enough.

## A picture of the console

`<div class="shot">` with an `img` of a file in `docs/assets/console/`, which only `make docs-pictures` writes. One claim about it in the title. A
whole page is unreadable from the back row, so use it to show that a thing exists and where, never to be read.

## Shapes that stand in one deck

| Shape | Where |
| --- | --- |
| Events in the order of the feed, each with its number | `_tape`, `deck_02.py` |
| The steps of a job, as far as one life of it came | `_life`, `deck_02.py` |
| A table's directory with its tab, and a name as a label tied to it | `_folder` and `_tag`, `deck_04.py` |
| An opened envelope with the letter half out | `_letter`, `deck_07.py` |
| Many files, too small for a name | `_sheet`, `deck_08.py` |
| A file with its rows, one of them marked or hidden | `_file`, `deck_09.py` |
| A stretch of time as a bar | `_span`, `deck_11.py` |
| Several parts through the same time, each in its states | `_lanes`, `deck_12.py` |

## What goes wrong

| It looks like | Because | Do |
| --- | --- | --- |
| Boxes with names, joined by lines | the mechanism was named, not drawn | ask what a camera would see at that moment |
| A picture that needs a paragraph under it | two claims, or a form that answers another question | split it, or choose again |
| Everything is pink | everything was important | light only what the title names |
| A crowded drawing with small text | it shows the end state of a story | make it frames |
| A row of three cards with an icon and a sentence each | a bullet list in costume | one claim each, or the last slide |
| Lines crossing, or bending three times | the parts lie in the order they were thought of | put what talks together side by side |
| A slide that looks empty | the picture is small, not the slide | draw the things larger; do not add things |
