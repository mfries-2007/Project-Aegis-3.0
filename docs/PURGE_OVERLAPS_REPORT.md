# Purge-overlaps report

Generated 2026-10-05T11:47:25+00:00 by `python -X utf8 -m tools.purge_overlaps_report --write`.

This file is MEASUREMENT, not a decision. It records what enabling
`expanding_time_folds(purge_overlaps=True)` would change on the real
corpus. The shipped default is unchanged and stays unchanged until
whoever owns the threshold baselines decides otherwise.

## Corpus

- records loaded: 62
- eligible rows: 54
- context excluded: 8
- folds: 5 (minimum 30 training rows for a fold to be usable)
- holding periods measurable: NO

## Per fold

| fold | plan | train | test | embargo | purged | leakage_safe | usable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | shipped | 10 | 11 | 0 | 0 | None | False |
| 2 | shipped | 21 | 11 | 0 | 0 | None | False |
| 3 | shipped | 32 | 11 | 0 | 0 | None | True |
| 4 | shipped | 43 | 11 | 0 | 0 | None | True |
| 1 | purged | 10 | 11 | 0 | 0 | None | False |
| 2 | purged | 21 | 11 | 0 | 0 | None | False |
| 3 | purged | 32 | 11 | 0 | 0 | None | True |
| 4 | purged | 43 | 11 | 0 | 0 | None | True |

## Difference

- rows purged, shipped default: 0
- rows purged, purge on: 0
- folds leaking under the shipped default: none
- folds leaking with purging on: none
- folds whose training set changes: 0


## Recommendation

**UNDECIDABLE**

4/4 fold(s) carry no holding period, so overlap cannot be assessed at all. Reporting 'no leak found' here would be a check that never ran. Restore holding-period information (or run on a frame that has it) and re-measure.
