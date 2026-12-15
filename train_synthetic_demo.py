"""Train and evaluate a demo scorer on synthetic frames only."""
import json
from collections import Counter

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, confusion_matrix
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from generate_demo_dataset import generate
from silentsignal.config import settings
from silentsignal.fusion.features import Featurizer, feature_names
from silentsignal.fusion.model import RuleModel, TrainedModel
from silentsignal.server.ward import synthetic_calm_baseline


FEATURES = feature_names()
THRESHOLD = 0.50


def rows(frames, baseline):
    featurizer = Featurizer()
    for frame in frames:
        featurizer.add(frame)
        if frame["label"] in (0, 1, 2):
            features = featurizer.compute(frame["t"], baseline)
            yield features, int(frame["label"] > 0)


def metrics(model, examples):
    y = [label for _, label in examples]
    predicted = [model.predict(features)[0] >= model.threshold for features, _ in examples]
    tn, fp, fn, tp = confusion_matrix(y, predicted, labels=[0, 1]).ravel().tolist()
    return {
        "balanced_accuracy": float(balanced_accuracy_score(y, predicted)),
        "true_negative": tn, "false_positive": fp, "false_negative": fn, "true_positive": tp,
        "threshold": model.threshold,
    }


def main():
    original = list(generate())
    variants = [
        list(generate(seed, person=f"synthetic-{seed}", noise=noise, intensity=intensity))
        for seed, noise, intensity in [(31, .85, .84), (42, 1.15, .95), (53, 1.30, .89),
                                       (71, 1.25, .81), (83, .90, .91), (97, 1.40, .97)]
    ]
    baseline = synthetic_calm_baseline()
    fit = [example for session in [original, *variants[:3]] for example in rows(session, baseline)]
    test = [example for session in variants[3:] for example in rows(session, baseline)]
    x = np.array([[feat[name] for name in FEATURES] for feat, _ in fit])
    y = [label for _, label in fit]
    pipeline = make_pipeline(
        StandardScaler(), LogisticRegression(C=.3, class_weight="balanced", max_iter=2000, random_state=0)
    ).fit(x, y)
    artifact = {"pipeline": pipeline, "features": FEATURES, "threshold": THRESHOLD, "kind": "logreg"}
    result = {
        "data": "synthetic only; all sessions share the same scenario templates",
        "train_sessions": 4, "test_sessions": 3, "train_frames": len(fit), "test_frames": len(test),
        "train_labels": dict(Counter(y)), "rule": metrics(RuleModel(), test),
        "logreg": metrics(TrainedModel(artifact), test),
    }
    artifact["meta"] = result
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, settings.models_dir / "synthetic-demo.joblib")
    (settings.models_dir / "synthetic-demo-metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
