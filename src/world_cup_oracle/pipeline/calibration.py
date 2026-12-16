from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
from typing import Any

from world_cup_oracle.attack_defense import build_components, profile_from_goal_totals
from world_cup_oracle.calibration import attack_defense_grid, calibration_bin_rows
from world_cup_oracle.calibration.attack_defense import (
    predict_matches,
    result_row,
    score_predictions,
)
from world_cup_oracle.config import AttackDefenseParameters, EloParameters
from world_cup_oracle.data.io import read_parquet, write_rows_parquet
from world_cup_oracle.data.schemas import parse_date
from world_cup_oracle.elo import compute_elo_ratings
from world_cup_oracle.pipeline.real_outputs import (
    build_real_tsi_ratings,
    cycle_goal_rates,
    fifa_team_names,
    filter_matches_to_fifa_teams,
)

VALIDATION_START = "2025-01-01"
TEST_START = "2026-01-01"
BASELINE_PARAMS = AttackDefenseParameters(profile_multiplier=0.0)


def _calibration_artifacts(
    interim_dir: str | Path,
    split_date: str,
    test_date: str,
) -> dict[str, list[dict[str, Any]]]:
    interim = Path(interim_dir)
    validation_start = parse_date(split_date)
    test_start = parse_date(test_date)
    fifa_points = read_parquet(interim / "fifa_points.parquet").to_dicts()
    ranking_dates = {parse_date(row["ranking_date"]) for row in fifa_points}
    if len(ranking_dates) != 1:
        raise ValueError("historical calibration requires one dated FIFA ranking snapshot")
    ranking_date = next(iter(ranking_dates))
    if not ranking_date < validation_start < test_start:
        raise ValueError("expected ranking_date < split_date (validation) < test_date")

    matches = filter_matches_to_fifa_teams(
        read_parquet(interim / "matches_cycle.parquet").to_dicts(),
        fifa_team_names(fifa_points),
    )
    train_matches, validation_matches, test_matches = [], [], []
    for row in matches:
        played = parse_date(row["date"])
        # Source resolution is one day; no same-day result may enter a fit.
        if ranking_date < played < validation_start:
            train_matches.append(row)
        elif validation_start <= played < test_start:
            validation_matches.append(row)
        elif played >= test_start:
            test_matches.append(row)
    if not (train_matches and validation_matches and test_matches):
        raise ValueError("the chosen cuts must leave matches in training, validation, and test")

    # Fit only on matches before validation. The squads and market tables are for
    # the 2026 tournament snapshot and are not available at these historical cuts.
    validation_elo = compute_elo_ratings(
        fifa_points, train_matches, EloParameters(tournament_start=validation_start)
    )
    validation_tsi = {
        team: rating.tsi_model
        for team, rating in build_real_tsi_ratings(validation_elo, train_matches).items()
    }
    validation_goals = cycle_goal_rates(train_matches)
    grid_rows = []
    candidates = attack_defense_grid()
    for candidate_id, params in enumerate(candidates, start=1):
        components = build_components(
            validation_tsi, profile_from_goal_totals(*validation_goals, params=params)
        )
        predictions, skipped_count = predict_matches(validation_matches, components, params)
        score = score_predictions(predictions, skipped_count, params)
        grid_rows.append(
            {
                "candidate_id": candidate_id,
                "fit_before": validation_start.isoformat(),
                "fit_match_count": len(train_matches),
                "ranking_date": ranking_date.isoformat(),
                **result_row(score, "validation"),
            }
        )
    best = min(
        grid_rows,
        key=lambda row: (row["log_loss"], row["score_negative_log_likelihood"], row["brier"]),
    )
    best_params = candidates[best["candidate_id"] - 1]
    summary_rows = [
        {"model": "attack_defense", "selection": "best_by_validation_log_loss", **best}
    ]

    # Freeze the chosen parameters before scoring test. Refit the team features
    # through validation, then keep them frozen throughout the entire test block.
    history = train_matches + validation_matches
    test_elo = compute_elo_ratings(
        fifa_points, history, EloParameters(tournament_start=test_start)
    )
    test_tsi = build_real_tsi_ratings(test_elo, history)
    test_profiles = profile_from_goal_totals(*cycle_goal_rates(history), params=best_params)
    models = [
        (
            "attack_defense",
            "best_by_validation_log_loss",
            best["candidate_id"],
            best_params,
            build_components(
                {team: rating.tsi_model for team, rating in test_tsi.items()}, test_profiles
            ),
        ),
        (
            "elo_poisson_baseline",
            "fixed_baseline",
            0,
            BASELINE_PARAMS,
            build_components({team: rating.tsi_base for team, rating in test_tsi.items()}),
        ),
    ]
    bin_rows, prediction_rows = [], []
    for name, selection, candidate_id, params, components in models:
        predictions, skipped_count = predict_matches(test_matches, components, params)
        score = score_predictions(predictions, skipped_count, params)
        metadata = {
            "model": name,
            "candidate_id": candidate_id,
            "fit_before": test_start.isoformat(),
            "fit_match_count": len(history),
            "ranking_date": ranking_date.isoformat(),
        }
        summary_rows.append(
            {**metadata, "selection": selection, **result_row(score, "test")}
        )
        bin_rows.extend(
            {**metadata, "split": "test", **row} for row in calibration_bin_rows(predictions)
        )
        prediction_rows.extend(
            {**metadata, "split": "test", **asdict(prediction)} for prediction in predictions
        )

    return {
        "calibration_attack_defense_grid.parquet": grid_rows,
        "calibration_attack_defense_summary.parquet": summary_rows,
        "calibration_attack_defense_bins.parquet": bin_rows,
        "calibration_attack_defense_predictions.parquet": prediction_rows,
    }


def calibrate_attack_defense_rows(
    interim_dir: str | Path = "data/interim",
    split_date: str = VALIDATION_START,
    test_date: str = TEST_START,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    artifacts = _calibration_artifacts(interim_dir, split_date, test_date)
    return (
        artifacts["calibration_attack_defense_grid.parquet"],
        artifacts["calibration_attack_defense_summary.parquet"],
        artifacts["calibration_attack_defense_bins.parquet"],
    )


def write_attack_defense_calibration_outputs(
    interim_dir: str | Path = "data/interim",
    output_dir: str | Path = "data/processed",
    split_date: str = VALIDATION_START,
    test_date: str = TEST_START,
) -> list[Path]:
    artifacts = _calibration_artifacts(interim_dir, split_date, test_date)
    written = []
    for filename, rows in artifacts.items():
        path = Path(output_dir) / filename
        write_rows_parquet(rows, path)
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calibrate attack/defense on a historical validation block, then test it."
    )
    parser.add_argument("--interim-dir", default="data/interim")
    parser.add_argument("--output-dir", default="data/processed")
    parser.add_argument(
        "--split-date", default=VALIDATION_START, help="First date of validation (inclusive)."
    )
    parser.add_argument(
        "--test-date", default=TEST_START, help="First date of the held-out test (inclusive)."
    )
    args = parser.parse_args()

    for path in write_attack_defense_calibration_outputs(
        interim_dir=args.interim_dir,
        output_dir=args.output_dir,
        split_date=args.split_date,
        test_date=args.test_date,
    ):
        print(path)


if __name__ == "__main__":
    main()
