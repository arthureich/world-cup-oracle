from __future__ import annotations

import pytest

from world_cup_oracle.attack_defense import split_attack_defense
from world_cup_oracle.calibration import evaluate_attack_defense_parameters
from world_cup_oracle.config import AttackDefenseParameters
from world_cup_oracle.data.io import read_parquet, write_rows_parquet
from world_cup_oracle.pipeline.calibration import write_attack_defense_calibration_outputs


def test_evaluate_attack_defense_parameters_scores_predictions() -> None:
    components = {
        "A": split_attack_defense("A", tsi=12.0, profile=0.0),
        "B": split_attack_defense("B", tsi=10.0, profile=0.0),
    }
    result = evaluate_attack_defense_parameters(
        [
            {
                "match_id": "m1",
                "date": "2024-01-01",
                "team_a": "A",
                "team_b": "B",
                "goals_a": 2,
                "goals_b": 0,
                "home_team": "A",
                "neutral_site": False,
            }
        ],
        components,
        AttackDefenseParameters(base_goals=1.25, k=0.08, host_gamma=0.1),
    )

    assert result.match_count == 1
    assert result.skipped_count == 0
    assert result.brier >= 0.0
    assert result.log_loss >= 0.0
    assert result.score_negative_log_likelihood >= 0.0


@pytest.fixture
def calibration_inputs(tmp_path, monkeypatch):
    interim = tmp_path / "interim"
    write_rows_parquet(
        [
            {"team": "A", "fifa_points": 1600.0, "ranking_date": "2022-12-22", "fifa_rank": 1},
            {"team": "B", "fifa_points": 1500.0, "ranking_date": "2022-12-22", "fifa_rank": 2},
        ],
        interim / "fifa_points.parquet",
    )
    matches = [
        {
            "match_id": match_id,
            "date": played,
            "team_a": "A",
            "team_b": "B",
            "goals_a": goals_a,
            "goals_b": goals_b,
            "match_type": "friendly",
            "home_team": "A",
            "neutral_site": False,
        }
        for match_id, played, goals_a, goals_b in [
            ("pre-ranking", "2022-12-21", 0, 9),
            ("ranking-day", "2022-12-22", 9, 0),
            ("train", "2024-01-01", 2, 1),
            ("validation", "2025-01-01", 1, 1),
            ("first-test", "2026-01-01", 0, 1),
            ("later-test", "2026-02-01", 1, 1),
        ]
    ]
    write_rows_parquet(matches, interim / "matches_cycle.parquet")
    monkeypatch.setattr(
        "world_cup_oracle.pipeline.calibration.attack_defense_grid",
        lambda: [
            AttackDefenseParameters(base_goals=1.2, k=0.05, host_gamma=0.0),
            AttackDefenseParameters(base_goals=1.3, k=0.09, host_gamma=0.1),
        ],
    )
    return interim, matches


def test_calibration_records_historical_cuts_and_compares_the_same_matches(
    tmp_path, calibration_inputs
) -> None:
    interim, _ = calibration_inputs
    processed = tmp_path / "processed"
    written = write_attack_defense_calibration_outputs(interim, processed)

    assert {path.name for path in written} == {
        "calibration_attack_defense_grid.parquet",
        "calibration_attack_defense_summary.parquet",
        "calibration_attack_defense_bins.parquet",
        "calibration_attack_defense_predictions.parquet",
    }
    grid = read_parquet(processed / "calibration_attack_defense_grid.parquet")
    summary = read_parquet(processed / "calibration_attack_defense_summary.parquet")
    predictions = read_parquet(processed / "calibration_attack_defense_predictions.parquet")
    assert grid["split"].to_list() == ["validation", "validation"]
    assert grid["fit_match_count"].to_list() == [1, 1]
    assert grid["match_count"].to_list() == [1, 1]
    assert summary["fit_before"].to_list() == ["2025-01-01", "2026-01-01", "2026-01-01"]
    assert summary["fit_match_count"].to_list() == [1, 2, 2]
    assert summary["candidate_id"][0] == summary["candidate_id"][1]
    assert summary["model"].to_list() == [
        "attack_defense", "attack_defense", "elo_poisson_baseline"
    ]
    assert predictions["match_id"].to_list() == [
        "first-test", "later-test", "first-test", "later-test"
    ]


def test_future_results_do_not_change_held_out_predictions_or_parameter_selection(
    tmp_path, calibration_inputs
) -> None:
    interim, matches = calibration_inputs
    original = tmp_path / "original"
    changed = tmp_path / "changed"
    candidates_file = "calibration_attack_defense_grid.parquet"
    predictions_file = "calibration_attack_defense_predictions.parquet"
    write_attack_defense_calibration_outputs(interim, original)

    matches[-1] = {**matches[-1], "goals_b": 12}
    write_rows_parquet(matches, interim / "matches_cycle.parquet")
    write_attack_defense_calibration_outputs(interim, changed)

    assert read_parquet(original / candidates_file).equals(read_parquet(changed / candidates_file))
    before = read_parquet(original / predictions_file)
    after = read_parquet(changed / predictions_file)
    forecasts = [
        "model", "candidate_id", "fit_before", "match_id",
        "lambda_a", "lambda_b", "p_win_a", "p_draw", "p_win_b",
    ]
    assert before.select(forecasts).equals(after.select(forecasts))
    assert before["outcome"].to_list() != after["outcome"].to_list()


def test_calibration_rejects_a_ranking_from_the_validation_period(
    tmp_path, calibration_inputs
) -> None:
    interim, _ = calibration_inputs
    with pytest.raises(ValueError, match="ranking_date < split_date"):
        write_attack_defense_calibration_outputs(
            interim, tmp_path / "processed", split_date="2022-12-22"
        )
