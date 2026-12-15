"""Train the fusion classifier with leave-one-person-out cross-validation.

Compares logistic regression (interpretable, the default) with gradient boosting, and also
scores the hand-weighted rule on the same data. The alert threshold is the one with the
highest episode recall at <= 1 false alarm per hour of calm data (out-of-fold predictions).

    python -m training.train
Outputs: data/models/model.joblib, model.json, oof.csv, rule.json
"""
from __future__ import annotations

import json
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from silentsignal.config import settings
from silentsignal.fusion.features import feature_names
from silentsignal.fusion.model import RuleModel
from training.metrics import choose_threshold

DATASET = settings.models_dir / "dataset.csv"
MIN_PEOPLE, MIN_POS_S, MIN_NEG_S = 2, 60, 180


def make_models() -> dict:
    return {
        "logreg": lambda: Pipeline([("scale", StandardScaler()),
                                    ("clf", LogisticRegression(C=0.3, class_weight="balanced", max_iter=2000))]),
        "gboost": lambda: Pipeline([("clf", HistGradientBoostingClassifier(max_depth=3, learning_rate=0.08,
                                                                          max_iter=150, l2_regularization=1.0,
                                                                          class_weight="balanced"))]),
    }


def rule_scores(df: pd.DataFrame) -> np.ndarray:
    rm = RuleModel()
    feats = feature_names()
    return np.array([rm.predict(dict(zip(feats, row)))[0] for row in df[feats].to_numpy()])


def main() -> None:
    if not DATASET.exists():
        raise SystemExit("no dataset: run python -m training.build_dataset first")
    df = pd.read_csv(DATASET)
    feats = feature_names()
    sustain = settings.alert_sustain_s
    out = settings.models_dir

    if df.empty:
        print("dataset is empty: the hand-weighted rule model stays active")
        return

    df["y"] = (df["label"] >= 1).astype(int)
    df["score_rule"] = rule_scores(df)
    rule_thr, rule_res = choose_threshold(df, "score_rule", sustain)
    (out / "rule.json").write_text(json.dumps({"threshold": rule_thr, "metrics": rule_res}, indent=2))
    print(f"rule model: threshold {rule_thr:.2f} -> {rule_res}")

    n_people = df["person"].nunique()
    pos_s, neg_s = int(df["y"].sum()), int((df["y"] == 0).sum())
    enough = n_people >= MIN_PEOPLE and pos_s >= MIN_POS_S and neg_s >= MIN_NEG_S
    if not enough:
        df.to_csv(out / "oof.csv", index=False)
        (out / "model.joblib").unlink(missing_ok=True)
        (out / "model.json").write_text(json.dumps({"kind": "rule", "threshold": rule_thr, "reason":
            f"too little data ({n_people} people, {pos_s}s pain, {neg_s}s calm; need >= {MIN_PEOPLE}, "
            f"{MIN_POS_S}s, {MIN_NEG_S}s)", "trained_at": datetime.now().isoformat(timespec="seconds")}, indent=2))
        print(f"too little data for a trained model ({n_people} people, {pos_s}s pain, {neg_s}s calm): "
              "the hand-weighted rule stays active")
        return

    X, y, groups = df[feats].to_numpy(float), df["y"].to_numpy(), df["person"].to_numpy()
    results = {}
    for name, make in make_models().items():
        oof = np.zeros(len(df))
        for tr, te in LeaveOneGroupOut().split(X, y, groups):
            if len(np.unique(y[tr])) < 2:
                oof[te] = 0.0
                continue
            m = make().fit(X[tr], y[tr])
            oof[te] = m.predict_proba(X[te])[:, 1]
        df[f"score_{name}"] = oof
        thr, res = choose_threshold(df, f"score_{name}", sustain)
        results[name] = (thr, res)
        print(f"{name}: LOPO threshold {thr:.2f} -> {res}")

    # logistic regression is the default; switch only if boosting is clearly better at the same FA budget
    lr_rec = results["logreg"][1]["recall"]
    gb_rec = results["gboost"][1]["recall"]
    chosen = "gboost" if (gb_rec == gb_rec and (lr_rec != lr_rec or gb_rec >= lr_rec + 0.10)) else "logreg"
    thr = results[chosen][0]
    final = make_models()[chosen]().fit(X, y)
    meta = {"kind": chosen, "threshold": thr, "lopo": {k: {"threshold": v[0], **v[1]} for k, v in results.items()},
            "rule": {"threshold": rule_thr, **rule_res}, "n_people": n_people, "pos_s": pos_s, "neg_s": neg_s,
            "trained_at": datetime.now().isoformat(timespec="seconds"), "data": "acted by team members"}
    joblib.dump({"pipeline": final, "features": feats, "threshold": thr, "kind": chosen, "meta": meta},
                out / "model.joblib")
    (out / "model.json").write_text(json.dumps(meta, indent=2, default=float))
    df.to_csv(out / "oof.csv", index=False)
    print(f"saved {chosen} model, threshold {thr:.2f} -> {out / 'model.joblib'}")


if __name__ == "__main__":
    main()
