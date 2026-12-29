---
name: sjobod-presentations
description: "How to make a presentation, a slide or an explanatory drawing for Sjöbod that a room can follow: one claim and one picture per slide, few words, mechanisms drawn as the things they are (files, rows, a race frame by frame), and the depth in the notes. Use whenever you write, change, shorten or review a deck in docs/slides/, draw a diagram for a slide or a page of the documentation, plan a talk about any part of the system, or are told that slides are noisy, crowded, too wordy, too thin, or need better visuals, even when nobody says the word presentation."
---

# Presentations and pictures that explain

A listener can read or listen, not both. Every word on a slide is taken from what the speaker is saying, so a slide carries
**one claim, and the picture that shows it is true**. All else goes into the notes.

The test for a finished slide: somebody who looks up for five seconds knows what it claims and where to look.

| Read | When |
| --- | --- |
| [references/visual-forms.md](references/visual-forms.md) | before you draw: which form answers which question, with the kit's calls |
| [references/evidence.md](references/evidence.md) | when a rule here is questioned, or two of them pull apart: what the research found, and how strong it is |
| `docs/slides/05-a-write-end-to-end.md` and `docs/slides/diagrams/deck_05.py` | the model: read both before your first deck |
| `docs/slides/PLAN.md` | what each deck claims and owns, so that nothing is explained twice |

## The order of work

1. **Write the titles first, nothing else.** Each is a short sentence that claims something: "The store gives the name to one
   of them", not "Concurrency". Read them from top to bottom. If they do not tell the story by themselves, the deck has none
   yet, and no drawing will give it one.
2. **Cut claims.** A deck that says everything is remembered for nothing. Keep what the listener must leave with; a detail
   that answers a question somebody might ask goes in the notes of the slide where they would ask it.
3. **Choose a form for each claim** by the question it answers (table below), before you think of shapes.
4. **Draw it.** Start with everything grey. Then light the one thing the title is about.
5. **Take away.** Cover each element in turn: if the claim still stands, delete the element. Do the same with each word.
6. **Look at every slide** (`scripts/slides_preview.sh`), at the size of the sheet and not only at full size. What cannot be read
   there cannot be read from the back row.
7. **Check every fact against the code**, the title first. A short sentence invites "always", "only" and "never"; look for the
   exception before you write one.

## What a slide holds

`docs/slides/build.py` refuses a slide beyond the hard limit. Aim for the first column.

| | Aim | Hard limit |
| --- | --- | --- |
| Words on the slide, those in the picture included | 15 to 35 | 60 |
| Words in the title | 5 to 10 | 14 |
| Lines of code | 1 to 6, one or two of them lit | 10 |
| Rows of a table | none: draw it | 6 |
| Slides that show a picture | all but one or two | 80 % |
| Different things in a picture | 5 | about 9 |
| Text under the picture | none | one line |

More slides is fine. Four slides of ten seconds each are easier than one of forty, and the listener never sees what you have not
come to yet.

## Technical through names, not through prose

A deck for engineers is precise because its labels are the real ones. Label the thing with what the code calls it, and let the
picture carry the mechanism:

| Instead of | Draw |
| --- | --- |
| "The store guarantees that only one writer can create a given version." | the file named `5`, two arrows to it, `If-None-Match: *`, and `412` beside the loser |
| A bullet list of what is recorded with a commit | the version as a sheet, with four tags: `sjobod.run_id`, `sjobod.job`, `sjobod.inputs`, `sjobod.author` |
| A table of what happens when the process dies at each step | a time axis with the commit marked, and who finishes what on either side of it |
| Twenty lines of a function | the one line that decides, lit, and at most a few grey ones that say where it is |

SQL, longer code, captured output, exceptions and numbers with their conditions go into the notes. So does the reason for a choice,
unless the choice is the claim.

## Which picture

| The question | The form |
| --- | --- |
| What is it made of, where does it lie? | The thing itself: files in a bucket, rows in a table, boxes in boxes |
| Who talks to whom? | A map: at most five parts, one direction of reading, every arrow with one meaning |
| In what order? | Frames of one picture; a call sequence only when who asks whom is the point |
| Two at once, who wins? | Frames, with the two actors in magenta and blue and the thing they want in the middle |
| What can go wrong when? | A time axis, the deciding moment marked, the failure as a cross on it |
| What states can it be in? | Pills and arrows, the normal way along one straight line, the exits below it |
| What changed, how do they differ? | Two rows or two panels drawn alike, with the difference lit |
| How much? | Bars from zero, the value at the end, one of them lit |
| Who may do what? | Doors: the one that opens and the one that does not, for two people |
| What must I remember? | Three or four icons with a line each, as the last slide |

Details and recipes: [references/visual-forms.md](references/visual-forms.md).

**Draw the thing, not a box with its name.** A version is a sheet with a number on it, an event an envelope, a database a disk, a
refusal a cross. A box is for a program. The same thing looks the same in every deck; the vocabulary is in the reference.

**Frames beat both one full picture and an animation.** Show the same drawing on two to four consecutive slides and change one
thing each time. Nothing else may move, or the eye looks for a meaning in it. Each frame has its own title, which says what just
happened.

## Colour is a pointer

Everything is grey, and one thing is lit. The kit calls these tones:

| Tone | For |
| --- | --- |
| `plain` | what the picture is about |
| `faint` | context, or what an earlier frame showed |
| `lit`, `full` | where to look; `full` for the one that acts |
| `other` | the second of two actors, in blue, while both are in the picture. Never for variety |
| `dark` with a cross | refused, lost, failed. Without the cross it says nothing |
| `gone` | not there: not yet, or no longer |

If two things are lit, the title makes two claims. A path, or the two rows a title compares, counts as one. A colour never carries a meaning alone: a refusal also has its cross and its
code, a missing thing its dashed edge. The two actors' colours were checked for colour blindness; another pair needs the same check.

No legend: write the name beside the thing. No decoration: an icon stands for a thing or an act, or it goes.

## The notes

What the slide leaves out has to stand somewhere, or the deck is only thin. Under each slide, in an HTML comment:

- what to say, in the order to say it, in short spoken sentences;
- the exception to the title, if there is one, and the numbers with where they were measured;
- the reason, and the obvious alternative that was turned down, where a listener would ask;
- last, a line of its own: `Sources:` with the files in backticks, separated by commas. The build fails on a path that does
  not exist, and on a slide with no such line.

Do not read the slide aloud: hearing and reading the same words at once is worse than either.

## Making it

A deck is `docs/slides/NN-name.md` (Marp), its drawings `docs/slides/diagrams/deck_NN.py`, drawn at build time with
`svgkit.py` and never committed. A drawing is a function that returns a `Scene`:

```python
def _lost(step: int) -> Scene:
    s = Scene(430)  # its height; the width is the slide's 1160
    job = s.person(80, 170, "your job", icon="workflow", tone="lit")
    door = s.box(480, 90, 180, 160, "catalog", icon="door-open", tone="full")
    s.arrow([job.right, door.left], "append, key k7", tone="lit")
    if step == 2:
        s.cross(330, 205)
    return s


def draw(out: Path) -> None:
    film(out, "05-lost", 2, _lost)  # 05-lost-1.svg and 05-lost-2.svg
```

Sizes are the slide's own pixels. The build refuses text under 18 px, text that touches other text or runs out of its shape, a line
through text, shapes that half cover each other or leave the picture, and an arrow that is almost but not quite level. It lists
every such fault of the deck at once. When it refuses, move or remove something; do not shrink the text. What it does not see: an
icon or a cross on top of a name, and a line that runs behind a shape and seems to come out of it.

The kit holds what several decks need. A shape only one mechanism has is drawn in that deck, with `s.path`; before you make one, look
whether another deck has it ([the list](references/visual-forms.md#shapes-that-stand-in-one-deck)), and move it into the kit when a second deck
wants it.

```bash
scripts/slides_preview.sh 05 <directory>   # one deck in a few seconds: its words per slide, what the build would refuse, sheets of six slides
make slides                                # all of them as CI builds them, to site/slides
```

Then read the sheets as pictures. The checks find what collides; only looking finds a picture that says nothing.

## Before it is done

- [ ] The titles alone tell the story, and each is true without "usually".
- [ ] Each slide passes the five-second test, and one thing in it is lit.
- [ ] Between two frames, one thing changed.
- [ ] No slide has a sentence the picture already says.
- [ ] Every label is the name in the code, and every number has its source in the notes.
- [ ] No more than two slides in a row have the same layout, frames of one picture aside.
- [ ] What the thing does not do has a slide.
- [ ] You have looked at every sheet since the last change.
