# Historical temporal calibration

This backtest covers international matches before the 2026 World Cup. The July 12 dashboard snapshot
preserves the tournament forecasts as they were stored. This experiment does not change those
forecasts or validate them as point-in-time predictions.

## Protocol

| Role | Dates | Matches | How the results are used |
|---|---|---:|---|
| Fit | 2022-12-23 to 2024-12-31 | 2,162 | Fit Elo, strength of schedule and team goal profiles |
| Validation | 2025-01-01 to 2025-12-31 | 958 | Score 144 parameter combinations using features frozen before 2025 |
| Test | 2026-01-01 to 2026-06-10 | 303 | Score one selected model and the baseline using features frozen before 2026 |

The dated FIFA ranking from 2022-12-22 initializes Elo. Matches on or before that date are
excluded because the data have day-level resolution. Both teams must appear in the ranking.
The tournament squad and odds snapshots are outside this historical feature set.

The grid is ranked by validation log loss, then by negative score log-likelihood and Brier score.
Candidate 36 won with validation log loss 0.8550 and parameters
`base_goals=1.15`, `k=0.14`, `host_gamma=0.22` and `profile_multiplier=1.1`.
After selection, Elo and the other team features are refitted with the 3,120 matches before
2026. Score outcomes from the test block only enter evaluation. Team strength and parameters are
frozen throughout the block.

The Elo + Poisson reference uses the same FIFA initialization and Elo history, the same scoring
engine and the repository's default goal parameters. Its rating excludes the schedule adjustment
and its goal profiles are zero. Its parameters are fixed rather than selected on the test set.
This comparison combines model features and parameter selection. It cannot attribute the
difference to any single component.

## Held-out results

| Model | Matches | Log loss ↓ | Brier ↓ | Score NLL ↓ | ECE ↓ |
|---|---:|---:|---:|---:|---:|
| Elo, schedule strength and goal profiles | 303 | 0.9030 | 0.5293 | 2.9369 | 0.0439 |
| Elo + Poisson reference | 303 | 0.9222 | 0.5409 | 2.9694 | 0.0354 |

The extended model reduced log loss by 0.0192 and Brier by 0.0116 on this block.
The reference had lower expected calibration error by 0.0085. These are descriptive differences
for one historical split. The test is isolated from parameter selection in code, and the
underlying results are already public. The experiment provides no independent evidence of
prospective performance. The grid scores and bins supersede the historical calibration artifacts
produced with full-cycle ratings and goal rates.

## Reproduce

Run from the repository root after installing the project.

```bash
python -m world_cup_oracle.pipeline.calibration --output-dir /tmp/oracle-calibration
pytest tests/test_calibration.py -q
```

The calibration reads only `data/interim/fifa_points.parquet` and
`data/interim/matches_cycle.parquet`. It writes a validation grid, selected-model and baseline
summary, classwise test bins and test predictions. Each prediction includes the match ID, date,
exclusive fit cutoff (`fit_before`), model, expected goals, probabilities and realized result.
A regression test changes a later result and checks that the parameter grid and earlier test
forecasts are identical while the realized outcome changes.
