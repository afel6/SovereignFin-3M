"""Gradient-boosted trees on the point-in-time transaction features."""

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

from rdl_engine.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS

MAX_ITER = 300
LEARNING_RATE = 0.05
POSITIVE_CLASS = 1
# With torch loaded in the same process, the two OpenMP runtimes spin against each other
# and a multi-threaded fit runs about 15x slower; one thread fits 100k rows in about 10 s.
OPENMP_THREADS = 1


def fit_gbdt(features: pd.DataFrame, y: np.ndarray, seed: int) -> HistGradientBoostingClassifier:
    model = HistGradientBoostingClassifier(
        max_iter=MAX_ITER,
        learning_rate=LEARNING_RATE,
        class_weight="balanced",
        categorical_features=list(CATEGORICAL_COLUMNS),
        early_stopping="auto",
        random_state=seed,
    )
    with threadpool_limits(limits=OPENMP_THREADS, user_api="openmp"):
        return model.fit(features[list(FEATURE_COLUMNS)], np.asarray(y))


def predict_gbdt(model: HistGradientBoostingClassifier, features: pd.DataFrame) -> np.ndarray:
    with threadpool_limits(limits=OPENMP_THREADS, user_api="openmp"):
        proba = model.predict_proba(features[list(FEATURE_COLUMNS)])
    return np.asarray(proba[:, POSITIVE_CLASS], dtype=np.float64)
