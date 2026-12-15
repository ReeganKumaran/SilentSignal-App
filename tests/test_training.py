"""Pipeline tests on SYNTHETIC sessions (checks the code runs and behaves; not a metric)."""
import json

import numpy as np

from silentsignal.fusion.features import feature_names
from silentsignal.sim.scripted import session
from training import build_dataset, metrics
from training.train import rule_scores

SEGS = [("calm", 150, 0), ("talking", 40, 0), ("mild", 40, 1), ("calm", 60, 0), ("strong", 40, 2), ("calm", 60, 0)]


def _write(tmp_path, person, seed):
    p = tmp_path / f"{person}_20261213-120000.jsonl"
    with open(p, "w") as f:
        for fr in session(SEGS, seed=seed, person=person):
            f.write(json.dumps(fr) + "\n")


def test_build_dataset_and_rule_scores(tmp_path):
    _write(tmp_path, "a", 1)
    _write(tmp_path, "b", 2)
    df = build_dataset.build(tmp_path)
    assert set(df.person) == {"a", "b"}
    assert list(df.columns[: len(feature_names())]) == feature_names()
    assert df["baseline_calibrated"].all()
    df["score_rule"] = rule_scores(df)
    calm = df[(df.label == 0) & (df.session.str.startswith("a"))]["score_rule"]
    strong = df[df.label == 2]["score_rule"]
    assert strong.median() > calm.median() + 0.3


def test_threshold_choice_respects_false_alarm_budget(tmp_path):
    _write(tmp_path, "a", 1)
    df = build_dataset.build(tmp_path)
    df["score_rule"] = rule_scores(df)
    thr, res = metrics.choose_threshold(df, "score_rule", sustain_s=15)
    assert res["fa_per_hour"] <= 1.0
    assert res["episodes"] == 2


def test_simulate_alerts_and_episodes():
    ts = np.arange(100.0)
    scores = np.where((ts >= 20) & (ts < 60), 0.9, 0.1)
    assert metrics.simulate_alerts(ts, scores, 0.5, 15) == [35.0]
    labels = np.where((ts >= 18) & (ts < 60), 1, 0)
    assert metrics.pain_episodes(ts, labels) == [(18.0, 59.0)]
    r = metrics.session_alert_stats(ts, labels, scores, 0.5, 15)
    assert r["detected"] == 1 and r["false_alarms"] == 0 and r["latencies"] == [17.0]
