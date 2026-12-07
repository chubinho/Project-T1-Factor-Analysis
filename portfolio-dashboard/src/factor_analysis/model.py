import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


def make_model(numeric, categorical, seed, trees=160, kind="nonlinear", leaf=2):
    transforms = []
    if numeric:
        transforms.append(("numeric", Pipeline([
            ("impute", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)),
            ("scale", StandardScaler()),
        ]), numeric))
    if categorical:
        transforms.append(("category", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical))
    estimators = {
        "nonlinear": ExtraTreesRegressor(n_estimators=trees, min_samples_leaf=leaf,
                                         random_state=seed, n_jobs=1),
        "linear": Ridge(alpha=1.0),
        "constant": DummyRegressor(strategy="mean"),
    }
    return Pipeline([("encode", ColumnTransformer(transforms)), ("model", estimators[kind])])


def metrics(actual, predicted):
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    residual = actual - predicted
    denominator = float(np.sum((actual - actual.mean()) ** 2))
    return {"mae": float(np.mean(np.abs(residual))),
            "rmse": float(np.sqrt(np.mean(residual ** 2))),
            "r2": float(1 - np.sum(residual ** 2) / denominator) if denominator > 0 else None}
