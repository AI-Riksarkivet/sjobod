# What the rules rest on

Collected in December 2026. The network this was written from reaches no journal site, so most papers were read as abstracts and
summaries in search results, not in full. Go to the source before you quote a number from here.

## Settled well enough to build on

**Leave out what is not needed (coherence).** Removing extra words, pictures and sounds helped in 18 of 19 experiments, with a median effect of
0.86. This is the strongest finding here, and the one behind the word limits.
[Mayer's principles, a review](https://www.unh.edu/teaching-learning-resource-hub/sites/default/files/media/2023-06/itow-research-based-principles-for-designing-multimedia-instruction-mayer.pdf)

**Decoration hurts a little.** A meta-analysis of 50 experiments and 20,883 students found a small negative effect of interesting but
irrelevant details, mostly through the load they add. Hence: an icon stands for something, or it goes.
[Summary of the 2026 analysis](https://www.eurekalert.org/news-releases/1127304),
[overview](https://en.wikipedia.org/wiki/Seductive_details)

**Point at what matters (signalling).** Median effect 0.41 to 0.70. In charts, the same: grey first, then one colour, a title that says what to
see, and names beside the lines in place of a legend.
[Decluttering and focus in charts](https://visualcognition.psych.northwestern.edu/publications/Ajani_Declutter_2021.pdf),
[Storytelling with Data](https://www.storytellingwithdata.com/blog/two-tips-for-better-graphs)

**Put the label on the thing (contiguity).** A diagram helps when it puts together what is used together, so that nobody has to search. It is no help just for being
a diagram.
[Larkin and Simon 1987](https://mechanism.ucsd.edu/bill/teaching/F12/cs200/Readings/larkin.whyadiagramissometimesworth.1987.pdf)

**Position and length are read best**, then angle, then area.
[Cleveland and McGill](https://vis.arc.vt.edu/%7Enpolys/projects/safas/science.pdf)

**Frames over animation.** Moving pictures rarely beat still ones, because they go by too fast and show more than the still ones. Steps that the viewer
can stay on do well. Arrows turn a picture of parts into a picture of steps, so they need one meaning.
[Tversky, Morrison and Bétrancourt 2002](https://www.uky.edu/~gmswan3/609/Tversky_2002.pdf),
[Tversky on diagrams](https://www.tc.columbia.edu/faculty/bt2158/faculty-profile/files/2011_Tversky_VisualizingThoughts.pdf)

**The same design, repeated, makes a difference visible.** It needs the same scale, places and colours in each panel.
[Small multiples in practice](https://www.pewresearch.org/decoded/2018/12/20/how-pew-research-center-uses-small-multiple-charts/)

**What helps a beginner can slow an expert.** Text woven into a diagram helped novices and hindered those who already knew the subject. Decks for
engineers therefore keep the diagram and drop the explanation. A deck for others needs more words, or more frames.
[Expertise reversal](https://en.wikipedia.org/wiki/Expertise_reversal_effect),
[a study with diagrams](https://pubmed.ncbi.nlm.nih.gov/21443379/)

## Good advice, with weaker proof

**A sentence as the title, a picture as its proof (assertion and evidence).** With 110 engineering students: better understanding, fewer misconceptions, less load and
better recall later than with topic titles and bullets. On questions asked at once there was no difference. A later study found less load and no
better understanding, and Farkas argues that not every slide needs a picture and that lists are not wrong in themselves. So this is a strong default and
no law: 80 % of the slides, not all.
[Garner and Alley 2013](https://pure.psu.edu/en/publications/how-the-design-of-presentation-slides-affects-audience-comprehens/),
[the approach](https://www.scottjallen.net/sjablog/assertion-evidence),
[Farkas's criticism](https://faculty.washington.edu/farkas/dfpubs/Farkas-Assessment%20Of%20Alleys%20Slide%20Design.pdf)

**One idea per slide, about a minute each, and a takeaway for whoever looks up late.** From ten rules by a working scientist, on experience more than
experiment.
[Naegle 2021](https://journals.plos.org/ploscompbiol/article/file?id=10.1371%2Fjournal.pcbi.1009554&type=printable)

**Slides are no document.** A deck that must also be read alone fails as both. Slides hold least, notes more, a handout most.
[Slideuments](https://martinfowler.com/bliki/Slideument.html)

**People have one language processor.** Reading and listening compete for it. Winston's rules of thumb follow from that: fewer words, and type of at least 24
points, since a room that cannot read it gets nothing. On our slides 24 points are 32 px: titles meet it (38 px), labels in a picture do not (19 to 23 px).
[Notes on the lecture](https://calnewport.com/the-art-of-speaking/),
[the lecture](https://ocw.mit.edu/courses/res-tll-005-how-to-speak-january-iap-2018/pages/how-to-speak/)

**Code on a slide: a few lines, one of them lit, nothing beside it.** Conference speakers agree on this, and give limits from five to ten lines.
[Verou](https://lea.verou.me/2012/06/so-youve-been-invited-to-speak/),
[Test Double](https://testdouble.com/insights/optimizing-code-slides-for-clear-presentations-in-keynote)

**One level of detail per architecture diagram**, split above ten to fifteen boxes, every arrow labelled.
[C4 on notation](https://c4model.com/diagrams/notation)

**Symbols that differ in more than their outline, and few of them.** Most software diagrams use a box for everything and leave the reader to the text.
[Moody, the physics of notations](https://www.researchgate.net/publication/220071545_The_Physics_of_Notations_Toward_a_Scientific_Basis_for_Constructing_Visual_Notations_in_Software_Engineering)

## Mixed, so do not lean on it

**Concrete before abstract.** It helped in some studies of mathematics and made no difference in others, and concrete material can draw attention to itself. We draw
files and rows because they are what the system really handles, not because concrete is always better.
[A critical review](https://link.springer.com/article/10.1007/s10648-020-09581-7)

**Never say what the slide shows.** Repeating aloud a text that is on the slide hurt in the older studies (0.86) and hardly in the newer ones (0.10, for
captions). We avoid it because it bores, not because it is proven to harm.

## From our own decks

Two decks by this project's owner had a median of 76 and 82 words a slide, and pictures on 26 of 35 and 9 of 16 slides. The first version of the thirteen in
`docs/slides/` had a median between 103 and 178 words and a picture on every third slide, and was judged far too noisy. The limits in `SKILL.md`
were set below the first two.
