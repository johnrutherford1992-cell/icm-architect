# Review mode — measure a tree against ICM and report, change nothing

Read this when the person wants to know how a repo, folder or vault holds up as an agent workspace
("review this repo", "audit it against ICM", "is this structured well for agents") and does not
want it moved yet. The deliverable is one report. Restructure mode is what acts on it, later, and
only on the findings the owner picks.

Do not restate the invariants. They live in `SKILL.md`.

## The rules of this mode

- **Read-only.** Never move, write, rename or commit inside the tree under review. The report goes
  outside it, or where the owner says.
- **The tree's own evidence outranks ICM's defaults.** If the subject has measured what its agents
  read (an ablation, an audit, a lessons file), an invariant that evidence contradicts is a
  deliberate break: record it under "Breaks on purpose", never as a finding. "Add a contract to
  every folder" is not a finding in a repo that proved less text worked better.
- **The tree's change rules hold.** Each finding names the smallest change that fixes it, sized to
  the subject's own rules (one change per pull request, its title format, its checks).
- **A measurement is not a finding until a person or you confirm it by hand.** The script ranks; it
  does not judge.

## Steps

### 1 — Learn the house before measuring it

Read the subject's entry file (`AGENTS.md`, `CLAUDE.md`, or whatever it uses) and what it routes to
for its change rules. Then search for its own evidence about agent text:

```bash
grep -rliE 'ablation|agent[- ]text|prune|lessons|context window' --include='*.md' <ROOT> | grep -v node_modules
```

Write down, before any measuring: the entry file, the repeating unit of work (an app, a package, a
client), what plays the part of a contract, a check, a template and a generated index here, and
every result the subject already has about what agents need. Map names once ("an app's `CLAUDE.md`
is its contract; its verify skill is its check"). Do not recommend renames for ICM's sake: the
invariants are about jobs, not file names.

### 2 — Measure

```bash
python -I scripts/review.py <ROOT> --unit '<glob>' [--unit '<glob>' ...] --out <outside>/measure.md
```

`--unit` names the repeating units from step 1 (e.g. `apps/*/*`, `packages/*`, `.claude/skills/*`).
`--json` gives the same data for a script. The measurements and their invariants are listed at the
top of `scripts/review.py`.

### 3 — Confirm by hand

Open each flagged item before it becomes a finding. Known false positives:

- a backticked path that is generic ("an app's `src/main.tsx`") or conditional ("`seed.sql` if it
  exists");
- a link that is a site route in published content, not a file (the script skips most);
- a duplicate paragraph copied from a template on purpose: it is a drift risk, not an error, and
  worth a finding only if a copy already differs from the template;
- a large file that is a human record (a decision log, a spec, a port plan) and that no contract
  tells an agent to load whole.

Keep the confirmed ones; count the dropped ones in the report so the reader can see the filter.

### 4 — Walk it cold

Pick two or three real tasks from the subject's recent history (`git log --format='%s' -30`: the
merged change titles are the work people actually do). For each, start at the entry file with no
memory and count the reads to (a) the contract for that unit, (b) the check that proves the change.
Record hops and rough tokens loaded. A walk that needs more than the entry file plus two reads, or
loads a file far over 8,000 tokens whole, is a finding. A walk that works is evidence too: say so.

### 5 — Write the report

Copy `assets/templates/review-report.md`. Every finding carries:

- the invariant it breaks, by number;
- the evidence: `path:line`, or the measurement, re-checked by hand;
- what it costs, in plain words (a wrong turn, a stale rule, tokens loaded for nothing);
- the smallest fix, sized as one change under the subject's rules;
- confidence: **confirmed** (seen in the file) or **likely** (inferred; say what would confirm it).

Order: what breaks a walk, then what drifts, then hygiene. Then list what holds up, what breaks on
purpose and why, and what the review did not measure (consumers outside the tree, runtime
behaviour, whether a doc is still true).

### 6 — Check

The owner reads the report and picks findings. Nothing in the subject changes until they do. Each
picked finding becomes its own change, in Restructure mode or the subject's own workflow.

## Failure modes

- Recommending more text to a repo whose evidence says less text worked. Read step 1 first.
- Reporting the script's output as findings without opening the files.
- Proposing an `AGENTS.md` rename or a `CONTEXT.md` per folder when the existing files already do
  those jobs.
- A finding with no fix, or a fix too big for one change.
- Calling the tree healthy because the script found little: the script cannot see whether a
  contract still tells the truth. The walk can.
