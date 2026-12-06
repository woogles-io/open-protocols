# SIU protocol - draft 0.3

SIU lets a front end drive any crossword-game analysis engine over a
line-based text protocol. SIU is not an acronym; it is just SIU.

## 0. Lineage

SIU is a fresh start on **UCGI**, the Universal Crossword Game Interface
César Del Solar drafted in 2023-24
([`ucgi/` in this repo](../ucgi/ucgi.md)),
itself a close translation of chess's UCI. A Macondo implementation was
started on its `ucgi` branch (2024, unmerged) and MAGPIE adopted UCGI's move
notation, but the two engines have since diverged. SIU keeps what UCGI got
right, drops what only made sense for chess, and adds what crossword-game analysis
needs. Section 15 lists every difference.

Draft 0.3 adds what a complete engine turned out to need: Macondo's Zig
engine implements every mode, and its sims, endgames and pre-endgames
report more than draft 0.2 had room for (section 16).

SIU is the engine-protocol member of a family of open formats:

| Format | Answers | Chess analogue |
| --- | --- | --- |
| CGP | What is the position? | FEN |
| SIU | How does a front end talk to an engine? | UCI |

## 1. Transport

- The front end starts the engine as a child process and talks over
  stdin/stdout. Other transports carry the same lines unchanged: `postMessage`
  to a WASM engine in a web worker, or a WebSocket through the local bridge
  (section 13). The engine writes nothing but protocol lines to stdout; logs
  go to stderr.
- One command per line, UTF-8, terminated by `\n` (engines also accept
  `\r\n`). Arbitrary whitespace between tokens is allowed.
- The engine must read input at all times, including while searching.
- The engine never searches without a `go`, and every `go` follows a
  `position`.
- An unknown command gets an `unknown-command` error (section 7) and is
  otherwise ignored. A command that is not expected (e.g. `stop` while idle)
  is ignored silently.
- Everything a front end needs goes over the protocol, never through files,
  so an engine can run in a browser or on another machine. A WASM engine
  reads its data files (lexica, leave files) through its host, under the
  names it would read below `DataPath`; the protocol does not carry them.

### Session state

A session is stateful, as a UCI session is: the engine keeps the options
set, the current position, and the results of its last search. What it
keeps, and for how long, is fixed:

- Options last until set again; the position until the next `position`
  (section 5). Work an engine caches across positions (tables, data it
  loaded) is its own, and it must not depend on it (section 5).
- The last search's results last until the next `position`, `go` or
  `siunewgame`. `result` queries read them (section 8), as often and in
  any order; a query never changes what a later search does.
- One search runs at a time (`busy`, section 6). A front end with several
  views of one engine decides which of them owns the last results; one
  that needs two searches at once starts two engines.

Why keep results: a chess search's results are small enough to stream (a
line per root move), but a crossword search's are not: a sim's heat maps and replies, a pre-endgame's orderings, an
inference's probability over every leave the opponent may have kept.
Streaming them would send large amounts nobody reads, and files would tie
the engine to the front end's machine. So the engine keeps
them and the front end asks for what it shows, as a poker solver answers
questions about the game tree it solved.

## 2. Formats

### Positions: CGP

Positions are CGP strings as specified in
[`cgp/` in this repo](../cgp).
SIU references CGP and never redefines it. The four core fields (board,
racks, scores, consecutive zero-score turns) are required; operations such
as `-lex` are optional (engines read the dash form and the deprecated
semicolon form). When an operation conflicts with a `setoption`, the
operation wins for that position.

Racks: the player on turn's field is what they hold. The opponent's field
holds the tiles the player on turn knows the opponent holds: empty when
nothing is known, part of a rack when some tiles are known (from a challenged
phony, a tracked exchange), all of it when the whole rack is known. Engines
use those tiles in every mode: a sim deals the opponent the known tiles and
draws the rest; a pre-endgame solves with them on the opponent's rack. With
`-oru` the opponent's field is ignored. With the bag empty, the opponent's
rack is whatever is unseen, written or not.

### Moves

UCGI move notation: fields joined by `.`, no spaces, so no quoting is ever
needed.

```
<coord>.<tiles>[.<rack>[.<challpts>[.<turnloss>]]]   tile play
ex.<tiles>[.<rack>]                                  exchange of known tiles
ex.<n>                                               exchange of n unknown tiles
pass                                                 pass, or a failed challenge
phony.<coord>.<tiles>                                a play challenged off (from CGP)
rack.<tiles>                                         not a move: the on-turn rack,
                                                     only as the last token of a moves list
```

- **Coordinates are CGP's,** as its `lm` (last move) operation defines them:
  rows are numbered 1-15, columns lettered A-O (Excel-style `AA`, `AB`, ...
  past 26 columns). Row first = horizontal (`8D.DJINN`), column first =
  vertical (`H11.MAZEY`). Engines emit uppercase column letters, as CGP
  does, and accept either case. The same convention is used by GCG; the
  UCGI draft's prose, which lettered the rows, is superseded.
- **Tiles are CGP's `lm` notation:** the whole main word, in order. Tiles
  already on the board are written as the letters they are, in parentheses
  (consecutive ones may share a pair), so the move says which tiles it
  places without the board: `8G.S(CAT)TER`, `H1.(Q)I`.
- There is no other form: through tiles unmarked (`8G.SCATTER`) or written
  as `.` (`8G.S...TER`), and other exchange prefixes (`exch.`), are
  `bad-move`.
- Blanks are lowercase in a tile play; a blank exchanged is `?`, as on a
  rack (`ex.?EI`). Multi-character tiles are bracketed: `[CH]`.
- Examples: `8D.DJINN.DIJNNR?`, `J1.sCRIEVE`, `8G.S(CAT)TER`, `ex.ABC.ABCDEFG`,
  `ex.4`, `pass`, `phony.H11.MAZEY`.
- The tile-play, exchange and phony forms are CGP's `lm` notation; SIU adds
  only the optional rack and challenge fields from UCGI, and `rack.`.

## 3. Handshake

```
> siu
< id name <engine> <version>
< id author <names>
< id protocol siu 0.3
< capability <cap> [<cap> ...]
< results <kind> [<kind> ...]
< option name <Name> type <check|spin|combo|button|string> [default <v>] [min <n>] [max <n>] [var <v> ...]
< ...
< siuok
```

The engine boots fast and does no heavy initialisation before `siuok`; a
front end may send `quit` right after it, just to learn the engine's options.

Capabilities: `gen`, `sim`, `infer`, `endgame`, `peg`, `auto`. A front end
must not send a `go` mode the engine did not declare. More describe
behaviour:

| Capability | Meaning |
| --- | --- |
| `stream` | Sends `info` during a search |
| `stop` | Honours `stop` mid-search |
| `seed` | `go ... seed <n>` makes searches reproducible (section 6) |
| `top` | Reports the best several moves (or leaves) where a mode has a best one (section 6) |
| `remoteeval` | May ask the front end to evaluate a neural network (section 9) |

An engine without `stream` and `stop`, such as a batch shim, sends only the
final result.

The `results` line lists the `result` queries the engine answers after a
search (section 8), by kind: `heatmap`, `scores`, and so on. An engine that
answers none leaves the line out. A query of a kind not listed is refused
with `unsupported-result`.

## 4. Options

```
> setoption name <Name> [value <v>]
> isready
< readyok
```

Names and values are case-insensitive and may contain spaces, but not the
words `name` or `value`. A `button` option takes no value. `setoption` is
sent only while the engine is idle. `isready` is answered with `readyok` once
all earlier input is processed (loading a lexicon included), immediately and
without stopping when a search is running. It is required once before the
first `go`.

### Reserved options

| Option | Type | Meaning |
| --- | --- | --- |
| `DataPath` | string | Directories with lexica, leave files and other strategy data; `;`-separated (from UCGI) |
| `EndgameHash` | spin | MB for endgame and pre-endgame hash tables; engines start small (from UCGI) |
| `Lexicon` | string | Short code, e.g. `CSW24`, for positions without `-lex` |
| `LetterDistribution` | string | e.g. `english`, for positions without `-ld` |
| `Leaves` | string | Leave file identifier |
| `WinPctTable` | string | Win % table identifier |
| `ChallengeRule` | combo | `void`, `single`, `double`, `triple`, `five_point`, `ten_point` |
| `Variant` | combo | `classic`, `wordsmog`, ... |
| `Threads` | spin | Default thread count for `go` |
| `Model` | string | Neural network the engine evaluates with; empty for none |

Engines may add their own options. Names starting `SIU_` are reserved for
this spec.

## 5. Setting the position

```
position cgp <cgp> [moves <move> ... [rack.<tiles>]]
siunewgame
```

- `moves` plays the listed moves from the CGP. Inference reads the
  opponent's last move, and needs the position before it: either the CGP of
  that position and the move in `moves`, or the CGP after the move with the
  move in its `-lm` operation (with its through tiles marked and its score).
- Each `position` replaces the previous one. Engines may cache work across
  positions, keyed by position, but must not depend on it.
- `siunewgame` says the next position comes from a different game. It is
  optional; front ends follow it with `isready`.

## 6. Searching

```
go [<mode>] [<parameter> ...]
stop
quit
```

Modes: `gen`, `sim`, `infer`, `endgame`, `peg`, `auto`. With no mode, `auto`
is assumed: the engine picks the phase, as BestBot and MAGPIE's PlayChooser
do, and says which (`info string mode <mode>`) before its first result.

| Parameter | Modes | Meaning |
| --- | --- | --- |
| `only <m> ...` | all but infer | Analyse only these moves |
| `also <m> ...` | gen, sim, endgame, peg | Add these to the engine's own candidates and report them, whatever `top` says; for annotation, the move actually played. A pre-endgame solves them whatever they leave in the bag, and never stops solving them early |
| `depth <n>` | sim, endgame, peg | Plies: sim look-ahead, endgame search depth, the depth of a pre-endgame's endgames |
| `iterations <n>` | sim | Sim iterations |
| `candidates <n>` | sim | How many of the engine's own candidates to sim |
| `top <n>` | gen, sim, infer, endgame, peg | Report the best n moves, or the n likeliest leaves (defaults: 1 for gen and endgame, all for sim and peg, the engine's choice for infer); moves given with `also` are reported besides |
| `movetime <ms>` | all | Search at most this many ms |
| `stopcondition <pct>` | sim | Stop when the leader is this % certain (e.g. `95`, `99`, `99.9`) |
| `firstwin` | endgame | Return as soon as any win is found |
| `useinference` | sim | Draw opponent racks from an inference of the last move (section 5) |
| `seed <n>` | sim, infer, auto | Seed the search's randomness: the same seed on one thread gives the same result |
| `threads <n>` | all | Threads for this search |

- Move lists run to the next parameter; a move never looks like one.
- Limits combine; the search ends at the first one reached, or when it is
  done (an endgame solved, a pre-endgame's every play valued). A sim with
  no limit (no `iterations`, `movetime` or `stopcondition`) runs until
  `stop`.
- An engine that knows a parameter but cannot honour it (e.g. Quackle has no
  `stopcondition`) answers `info string ignored <parameter>` and continues.
  It never ignores one silently.
- Engines may add parameters of their own for a mode (Macondo's pre-endgame
  takes `maxtilesleft`, for example). A parameter the engine does not know
  refuses the `go` (`info string error bad-go <token>`): the engine can't
  tell whether the next token is its value.
- A `go` that is refused (no position, a mode not declared, a bad
  parameter, nothing to infer) gets an error and no `bestmove`. A `go` that
  starts ends with exactly one `bestmove`: on `stop`, or when a limit is
  reached, the engine sends its final `info` lines, then `bestmove`.
  (`go infer` ends with `bestmove none`.)
- While a search runs the engine takes `stop`, `isready` and `quit`; any
  other command gets `info string error busy` and is dropped.

## 7. Output

`info` lines are a kind (`sim`, `endgame`, ...) followed by key/value
pairs, ending with at most one list (`line`, or a result's `counts`). Every
other token is a key or its value; a flag is a key with the value `1`. A
front end skips keys it does not know; an engine may add keys of its own.

### Provenance

Before the first result of every search, the engine says what produced it,
so numbers from different engines or leave generations are never compared by
accident:

```
info string provenance engine=<name>/<version> leaves=<id> winpct=<id> lexicon=<code> [model=<id>@<revision>] [<key>=<value> ...]
```

An engine may add keys of its own for other data a result depends on
(Macondo: `preendgame=<file>`, a pre-endgame table other than the
lexicon's).

### Progress

```
info progress time <ms> nodes <n> nps <n> [<key> <value> ...]
info string <rest of line>
```

As often as the engine likes (about once a second), how long the search
has run and how many positions it has visited, with keys of the mode's
own: a sim's rollouts so far and its leader (`iters <n> wp <x> eq <x> best
<m>`); an endgame's best move so far, from the last depth finished
(`depth <d> spread <n> best <m>`); a pre-endgame's endgames solved, and
its best play so far (`endgames <n> depth <d> points <p> best <m>`). `info string` is free text for people, never to be parsed (but for
the provenance, error and `ignored` lines this section defines).

### gen

```
info gen move <m> score <n> eq <x> leave <tiles>
```

One line per move, best first, `top` of them. An empty leave is `-`.

### sim

```
info sim move <m> score <n> leave <tiles> wp <x> wpse <x> eq <x> eqse <x> iters <n> [endgames <n> endgamewp <pct>] [rollouttime <ms>] [pruned 1] [ply<k>score <x> ply<k>sd <x> ply<k>bingo <pct> [ply<k>iters <n>] [ply<k>searched <n>] ...]
info sim status <reason> iters <n> [rollouts <n>] [time <ms>] [threads <n>]
```

- A set of `info sim move` lines, the best `top` candidates (default all)
  best first, comes with each progress line as the estimates converge; the
  set after the status line, before `bestmove`, is final. A best-arm sim
  spends its rollouts on its leaders, so a small `top` follows the
  contenders. Moves given with `also` come in every set, wherever they
  rank.
- `score` is the move's points, `leave` what it keeps (`-` for nothing),
  so that a front end needs no board of its own to show them.
- `wp` is win % (0-100), `eq` equity; `wpse` and `eqse` are their standard
  errors. `iters` counts the candidate's rollouts.
- `pruned 1`: a stopping rule that drops plays (Macondo's classic rule,
  say) stopped simming this candidate. Best-arm identification drops none;
  it gives the others fewer rollouts.
- `endgames`: how many of the candidate's rollouts reached an empty bag and
  were then scored by an endgame search rather than played on, and
  `endgamewp` their win %. Optional: an engine that searches no endgames
  leaves them out.
- `rollouttime`: the time the candidate's rollouts took, in milliseconds,
  added up over the engine's threads. Optional.
- Per ply k of the rollouts (1 = the opponent's reply): the mean score made,
  its standard deviation, the % of bingos, and optionally `ply<k>iters`, how
  many rollouts reached that ply (fewer than `iters` when rollouts end
  early: at the game's end, or at an endgame search whose line isn't
  counted, below).
- `ply<k>searched`: of the rollouts that reached ply k, how many got there
  along the line of an endgame search rather than by playing on. An engine
  that scores a rollout by searching its endgame may count the moves of
  the line that search found as the rollout's next plies, so that the
  play's per-ply figures go on past the empty bag; the line is what the
  search found, which a search that only looks for the result need not
  make the best line. Optional: an engine that counts no such plies leaves
  it out, and its rollouts that reach an endgame search reach no further
  ply.
- The final set is preceded by a status line giving why the sim stopped:
  `threshold` (`stopcondition` met), `iterations`, `movetime`, `stop`, or a
  reason of the engine's own (a rollout budget, say), and the iterations
  run. Optionally, `rollouts`, every rollout of every candidate (`iters`
  may count something else, such as an engine's samples of several
  rollouts), `time` the milliseconds since `go`, and `threads` how many
  the sim ran on.

### infer

```
info infer leaves <n> [<key> <value> ...]
info infer leave <tiles> prob <p> [<key> <value> ...]
```

The leaves the opponent may have kept after their last move with their
probabilities, most likely first, `top` of them: there can be over a
hundred thousand. The summary counts them all and may say how the read was
made (Macondo: `tau`, `sims`, and `bits`, how far the read moved from the
tile counts alone). A leave line may say how its probability was made
(Macondo: `rank`, `prior`, `likelihood`, and `measured <n>` or `imputed 1`).
A read stopped short says so first, `info infer status <stopped|movetime>`,
and gives the leaves from what it measured, if any, before `bestmove none`.

### endgame

```
info endgame depth <d> move <m> spread <n> exact <0|1> nodes <n> time <ms> line <m> ... [| <m> ...]
```

- `spread` is the change in the spread of the player on turn from now to
  the end of the game, if both sides play the line.
- `exact 1`: the value is proven; no line behind it stopped short of the end
  of the game, and no deeper search can change it. `exact 0`: it rests on
  estimates at the search's horizon.
- In `line`, a `|` separates the moves the search looked at from the
  engine's estimate of how the game finishes.
- After each depth, the best move's line, as the search deepens.
- With `top` above 1 or `also`, the final lines also give
  each move reported, ranked, before `bestmove`: the best `top`
  moves, best first (the second is the best move once the first is left
  out, and so on), then each move of `also` not among them.
  Their values are exact as the best's is.

```
info endgame rank <k> depth <d> move <m> spread <n> exact <0|1> nodes <n> time <ms> line <m> ...
```

### peg

```
info peg depth <d> endgames <n> time <ms> best <m> points <p>
info peg status <done|stopped|movetime> depth <d> endgames <n> time <ms> orderings <n>
info peg move <m> points <p> win <n> draw <n> loss <n> [spread <n>]
info peg move <m> cut 1
```

- A pre-endgame values each move over every ordering in which the unseen
  tiles can be drawn, counted with multiplicity (`orderings` in all). The
  opponent knows the bag and tries every reply. `win`, `draw` and `loss`
  count orderings; `points` is wins plus half the draws.
- Progress: a line after each depth of the endgames but the last.
- The final set: a status line (`stopped` or `movetime` when the results are
  those of the last depth finished), then one line per move, best first.
  `spread` breaks ties between moves with the same points; `cut 1`: the
  search stopped valuing the move once it could not be best.
- Per-tile and per-ordering results come from `result` queries (section 8).

An engine that explains a result says how one ordering plays out, as a
`peg-eventuality` told in steps, one line each:

```
go peg only <m> eventuality <tiles>
info peg-eventuality step play move <m> outcome <win|draw|loss> rack <tiles> opprack <tiles> bag <tiles>
info peg-eventuality step drawn rack <tiles> bag <tiles>
info peg-eventuality step reply move <m> tried <n> opprack <tiles> bag <tiles>
info peg-eventuality step nested depth <k> rack <tiles> opprack <tiles> bag <tiles> unseen <tiles> best <m> verdict <outcome>
info peg-eventuality step nested depth <k> bag <tiles> count <n> outcome <outcome> [actual 1]
info peg-eventuality step nested depth <k> reply <m>
```

The draws in `<tiles>` order. `play` is the move and how this ordering
ends for it; `drawn`, what the player then draws; `reply`, the opponent's
reply that decides the result and how many replies were tried to find it.
Then `nested`, at each later turn with tiles in the bag: the move chosen
across the orderings the player can't tell apart, each ordering's verdict,
and the opponent's reply to it.

### bestmove

```
bestmove <m>
```

### Errors

```
info string error <code> [<detail>]
```

Codes: `unknown-command`, `bad-position`, `bad-move`, `bad-go`,
`bad-option`, `unsupported-mode`, `unsupported-result`, `no-position`,
`busy`, `no-result`,
`bad-tiles`, `cannot-infer`, `data-not-found`. Engines may add their own.

## 8. Results after a search

Some results are too big to stream: which squares a sim's rollouts played
on, every reply they saw, each ordering of a pre-endgame, every leave an
inference weighed. The engine keeps a summary of its last search (until the
next `position`, `go` or `siunewgame`: section 1, Session state) and
answers queries about it:

```
> result <kind> [<argument> ...]
< info <kind> ...
< resultok
```

Plies count from 1, the opponent's reply to the candidate. `<m>` is a
candidate of the last sim, or a play of the last pre-endgame, written any
way SIU reads moves; answers write it as the engine does.

| Query | Answer |
| --- | --- |
| `result heatmap <m> <ply>` | `info heatmap move <m> ply <k> total <n> counts <n> ...`: of the `total` rollouts after `<m>` that reached ply k, how many placed a tile on each square, row by row |
| `result scores <m> <ply>` | `info scores move <m> ply <k> total <n> counts <score>:<n> ...`: how many moves at ply k scored each score (the scores no move made left out) |
| `result lanes <m> <ply>` | `info lane move <m> ply <k> lane <8\|H> count <n> meanscore <x> maxscore <n> bingos <n> best <m>` for each row (a number) and column (a letter) in which moves of two tiles or more were made, `best` the first with the lane's best score; then `info lanes move <m> ply <k> total <n> placements <n> single <n> scoreless <n>` (moves of two tiles or more, of one, and passes and exchanges) |
| `result followups <m> <ply>` | `info followup move <m> ply <k> reply <m> count <n> score <n> bingo <0\|1>` for each move made at ply k, most frequent first (`score` and `bingo` as it was the first time), then `info followups move <m> ply <k> total <n> other <n>` |
| `result tiles` | `info tiles tile <t> present <n> count <n>` for each tile: in how many of the opponent's sampled racks (at their reply) it was, and how many of it in all; then `info tiles racks <n>` |
| `result outcomes <m>` | `info outcome move <m> bag <tiles> outcome <win\|draw\|loss> count <n>`: each ordering of a pre-endgame's unseen tiles, in the order they are drawn |
| `result leave <tiles> ...` | `info infer leave <tiles> ...` for each leave, as the read's leave lines, whatever its rank; one the read left out says why with `excluded <why>` (Macondo: `excluded ruled-out`, `negligible` or `impossible`) |
| `result leaves [contains <tiles>] [top <n>]` | The likeliest leaves holding those tiles, as the read's leave lines (`top` of them, the engine's choice by default), then `info infer matched <n> prob <p>`: how many leaves hold them, and their probability in all |
| `result leavetiles` | `info infer leavetile <t> prob <p> expected <x>` for each tile the opponent may have kept: the probability they kept one at least, and how many they kept on average |
| `result pegtiles <m>` | `info pegtile move <m> tile <t> win <n> draw <n> loss <n>`: a pre-endgame's orderings by the tiles the player on turn draws after `<m>` (an ordering counts once for each tile drawn) |

- The answers are counts, so that front ends compute fractions and means
  as they like (a heat map's shading, a lane's share); an inference's are
  probabilities, as its leave lines are. `leave`, `leaves` and `leavetiles`
  answer after `go infer`, or after a sim that read first
  (`useinference`).
- The summaries are fixed in size, whatever the length of the search: a
  heat map is a counter per square, a follow-up table holds a bounded number
  of moves (the rest are counted in `other`, so totals stay exact). Engines
  table follow-ups for plies 1 and 2 at least.
- A query with nothing to answer from (no search kept, a ply past those
  summarized) gets `info string error no-result`, a candidate the search
  didn't have `info string error bad-move`, tiles it can't read `info
  string error bad-tiles`; then `resultok`.

## 9. Remote evaluation

An engine that evaluates positions with a neural network may hand the
evaluation to its front end: a WASM engine with no inference runtime, or one
sharing a GPU server. This is the one case where the front end answers the
engine:

```
< evalreq id <n> model <id> count <n> <base64 input>
> evalresp id <n> <base64 output>
```

The tensors' layout is the model's (its model card says it). The front end
answers every `evalreq`, in any order, while a search runs.

## 10. Example session

```
> siu
< id name MAGPIE 0.x
< id author MAGPIE authors
< id protocol siu 0.3
< capability gen sim infer endgame peg auto stream stop
< results heatmap scores lanes followups tiles outcomes leave leaves leavetiles pegtiles
< option name Lexicon type string default CSW24
< option name Threads type spin default 8 min 1 max 256
< siuok
> setoption name Lexicon value CSW21
> isready
< readyok
> position cgp 15/15/15/15/15/15/15/15/15/15/15/15/15/15/15 AEINRST/ 0/0 0
> go sim depth 2 movetime 30000 stopcondition 99 also 8H.NASTIER
< info string provenance engine=MAGPIE/0.x leaves=CSW21 winpct=winpct_english lexicon=CSW21
< info progress time 1000 nodes 52000 nps 52000 iters 800 wp 61.2 eq 74.1 best 8D.RETAINS
< info sim move 8D.RETAINS score 76 leave - wp 61.2 wpse 0.9 eq 74.1 eqse 1.1 iters 400
< info sim move 8H.NASTIER score 74 leave - wp 60.8 wpse 0.9 eq 73.6 eqse 1.2 iters 400
< ...
> stop
< info sim status stop iters 6400
< info sim move 8D.RETAINS score 76 leave - wp 61.4 wpse 0.4 eq 74.3 eqse 0.5 iters 3300
< ...
< bestmove 8D.RETAINS
> result heatmap 8D.RETAINS 1
< info heatmap move 8D.RETAINS ply 1 total 3300 counts 0 0 0 ...
< resultok
```

## 11. What SIU leaves out

Front-end concerns stay with the front end: no clocks (`1time`, `2inc`),
playing strength (`UCGI_LimitStrength`, `UCGI_Elo`), opponent identity
(`UCGI_Opponent`), registration or copy protection. These came from UCI's
engine-versus-human play and do not serve analysis.

## 12. Conformance

A shared test corpus (`conformance/`) of CGP positions and a harness that
drives any SIU engine and checks protocol behaviour: the handshake,
capabilities matching behaviour, `isready` while searching, `stop` answered
promptly, exactly one `bestmove` per `go`, legal moves, and exact endgame
results where a position has a known answer.

## 13. Local bridge

A browser cannot start a child process, so a web front end reaches engines
on the user's own machine through **`siu-bridge`**: a small local program
that launches configured engines and relays SIU lines over a WebSocket.
Compute and data files stay on the user's machine.

### Configuration

The bridge launches only the engines in its config, never anything else.

```toml
[[engine]]
id      = "macondo"
command = ["/usr/local/bin/macondo-zig"]

[[engine]]
id      = "magpie"
command = ["/opt/magpie/bin/magpie", "-mode", "siu"]
```

(The MAGPIE command is a placeholder: it has no SIU mode yet.)

### Connection

- Listens on `127.0.0.1` only *(open: pick a default port)*.
- **Origin allowlist:** a WebSocket upgrade is accepted only from origins in
  the config (e.g. `https://woogles.io`). Any page can try to reach
  localhost, so this check is mandatory.
- **Pairing:** on first use the bridge shows a one-time code; the front end
  asks the user for it and receives a revocable token for later connections.
- *(Open: Chrome and Firefox allow an https page to open `ws://localhost`;
  Chrome is adding local-network-access prompts and Safari has been
  stricter. Test all three.)*

### Bridge messages

Bridge-level lines start with `bridge`, so they never collide with engine
commands.

```
> bridge hello token <token>
< bridge ok 0.3
> bridge engines
< bridge engine macondo
< bridge engine magpie
< bridge enginesok
> bridge open magpie
< bridge opened magpie
```

After `bridge open`, every other line is relayed verbatim, starting with the
`siu` handshake. `bridge close` ends the engine process. One connection
drives one engine; a front end comparing engines opens several.

Results from a local engine stay local unless the user saves them, for
example into the game's annotation. The bridge sends nothing anywhere on its
own.

## 14. Engine survey (2026-11)

| | Macondo | MAGPIE | Quackle | Elise |
| --- | --- | --- | --- | --- |
| Interface today | Interactive shell; its Zig engine (`macondo-zig`) speaks SIU | Shell with async `stop`/`status`, `libmagpie`, WASM worker; `-hr false` table output, moves as `8d QI` | C++ library + bindings | Batch CLI over a GCG |
| CGP | Yes | Yes | No (adapter) | No (adapter) |
| Gen / sim | Yes | Yes, BAI stopping | Yes, fixed iterations | Yes |
| Inference | Yes | Yes | No | Yes |
| Endgame | Yes | Yes | Yes | Yes |
| Pre-endgame | Yes, 1-6 in the bag | Yes | Up to 2 in bag | Static evaluation only |
| License | GPL-3.0 | GPL-3.0 | GPL-3.0 | Unclear; ask the author |

## 15. Changes from UCGI

| Area | UCGI draft | SIU |
| --- | --- | --- |
| Handshake | `ucgi` / `ucgiok` | `siu` / `siuok`, plus `id protocol` and `capability` |
| Coordinates | Rows lettered, letter first = horizontal | CGP's: rows numbered, number first = horizontal (also GCG, MAGPIE) |
| Through tiles | The letters, unmarked | In parentheses, as CGP's `lm` (unmarked accepted) |
| Challenged-off plays | Not covered | `phony.<coord>.<tiles>` (from CGP) |
| Search kinds | One `go` | `go <mode>`: gen, sim, infer, endgame, peg, auto |
| Sim depth | `depth` | `depth`, plus `iterations` and `candidates` |
| Sim results | `score wp`, `score eq` | Per-candidate `info sim` with standard errors and per-ply stats |
| Endgame results | `score`, `pv` | `info endgame` with the spread, whether it is exact, and the `line`, split where the search ended |
| Pre-endgame results | `info peg` with the draws | Counts of orderings; per-tile and per-ordering results on request |
| Inference | Not covered | `go infer`, `info infer`, `useinference` |
| Results after a search | None | `result` queries |
| Neural networks | None | `Model` option, `evalreq` / `evalresp` |
| Provenance | None | Mandatory line naming engine, leaves, win % table, model |
| Unsupported parameters | Unspecified | `info string ignored <param>` |
| Moves to analyse | `searchmoves`, `alsosearchmoves` | `only`, `also` |
| General info | UCI's: `currmove`, `currmovenumber`, `hashfull`, `score` with bounds, `pv` | A progress line (`time`, `nodes`, `nps` and the mode's keys) and each mode's own lines |
| Clocks, strength, opponent, registration, copy protection | Present | Removed |
| `ucginewgame` | Present | Renamed `siunewgame` |
| Kept as is | | Transport rules, `isready`, `setoption`, option types, `stopcondition`, `firstwin`, `DataPath`, `EndgameHash`, `bestmove` |

## 16. Changes from draft 0.2

- Through tiles are written in parentheses, as CGP's `lm` has required
  since draft 0.2 was written.
- The opponent's rack field is the tiles known to be on it, used in every
  mode (CGP's recommendation, now a rule).
- Inference may read the last move from the CGP's `-lm` instead of `moves`.
- Handshake: `id protocol`, the capabilities `seed`, `top` and
  `remoteeval`, and the `results` line.
- `infinite` is gone: a search given no limit runs until it is done or
  stopped.
- `go`: `seed`, `candidates`, `top` (UCI's MultiPV, named for what it
  counts in every mode: moves, or an inference's leaves); `stopcondition`
  takes any %; a refused `go` gets no `bestmove`; `busy` while searching;
  unknown parameters refuse the `go`; `go auto` says which mode it chose.
- `searchmoves` and `alsosearchmoves` are `only` and `also`; UCI's general
  info (`currmove`, `hashfull`, `score` with bounds, `pv`) gives way to a
  progress line and each mode's own lines. SIU borrows UCI's shape, and
  names things as crossword players do.
- Sim: `score` and `leave`, `pruned`, per-ply stats, the best `top`
  candidates with each progress line, a status line with the reason it
  stopped.
- Infer: a summary line; leaves looked up after the read (`result leave`,
  `leaves`, `leavetiles`).
- Endgame: `exact`, `nodes`, `time`, the `|` in the line (now `line`, not
  `pv`), ranked `top` and `also` lines.
- Pre-endgame: any number of tiles in the bag; counts of orderings instead
  of the draws, a status line, `cut`, progress, eventualities.
- Session state spelled out (section 1); `result` queries (section 8),
  remote evaluation (section 9), the `Model` option and `model=` in
  provenance.
- More error codes.
- `info` lines are strict key/value pairs: progress is `info progress`, and
  flags and outcomes are keyed (`imputed 1`, `outcome win`, `excluded
  ruled-out`). A pre-endgame's eventuality is its own kind,
  `peg-eventuality`, told in steps (`step play`, `step reply`, ...).
- Moves are read in one notation, the one engines write: no unmarked or
  dotted through tiles, no `exch.`.
- The `results` capability is a handshake line listing the result kinds an
  engine answers; others are `unsupported-result`.

## 17. Open questions

1. *(Settled 2026-10-07: the name is SIU, and it lives here beside CGP.)*
2. *(Settled 2026-10-07: coordinates are CGP's.)*
3. **Whole-game analysis** (what the BestBot worker does): a `go` over a
   whole game, or left to the front end looping over positions? (Leaning:
   the front end loops, with `siunewgame` between games.)
4. **Native modes.** *(Macondo: its Zig engine speaks SIU.)* MAGPIE: a
   `-mode siu`, or an adapter over its shell?
5. *(Settled in 0.3: `id protocol siu <version>`.)*
6. **Remote evaluation's tensors**: whether SIU should fix an encoding
   (little-endian f32, shape in the request) or leave it to model cards.
