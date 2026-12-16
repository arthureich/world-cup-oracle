# Validation Report

Generated on: 2026-07-12

This retrospective report scores the stored group-stage probabilities. The artifacts lack per-match timestamps establishing that forecasts were frozen before kickoff. See the [historical temporal calibration](historical-temporal-calibration.md) for the separate pre-tournament backtest.

## Summary

- Completed matches: 72
- Brier Score: 0.5097
- Log Loss: 0.8749
- Score log-likelihood: -2.8853
- Score negative log-likelihood: 2.8853
- Expected calibration error: 0.1423

## Odds Comparison

- Status: missing_odds_file
- Matched odds rows: 0
- Notes: data\interim\odds_match_by_match.parquet was not found.

## Artifacts

- `data/processed/validation_match_predictions.parquet`
- `data/processed/validation_summary.parquet`
- `data/processed/validation_calibration_bins.parquet`
- `data/processed/validation_odds_comparison.parquet`
