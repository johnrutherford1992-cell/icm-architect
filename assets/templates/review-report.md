# ICM review: {subject}

{date} · commit `{commit}` · read-only: nothing in the subject was changed.

## Bottom line

{Two or three sentences: how the tree holds up as an agent workspace, and the one or two changes
worth making first.}

## Findings

| # | Finding | Invariant | Evidence | Fix (one change each) | Confidence |
|---|---|---|---|---|---|
| 1 | | | | | confirmed / likely |

{Ordered: breaks a walk, then drift, then hygiene. Measurements dropped as false positives: {n}.}

## Walk test

| Task (from recent history) | Reads to the contract | Reads to the check | Notes |
|---|---|---|---|

## What holds up

-

## Breaks on purpose

{Where the subject's own evidence overrides an ICM default, and the evidence.}

-

## Not measured

- What points into the tree from outside it (configs, scheduled jobs, other repos): ask the owner.
-

## Measurements

The raw output of `scripts/review.py` is in `{measure file}`.
