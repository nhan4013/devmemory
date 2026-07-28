"""Module 2: error clustering + routing classifier.

Pipeline: load errors (own DB + LogHub BGL alerts for volume) -> embed with
bge-m3 -> HDBSCAN -> validate with DBCV + noise_fraction (NOT silhouette — it
assumes convex clusters) -> XGBoost routes new errors into known clusters from
cheap engineered features -> StratifiedKFold CV, confusion matrix, PR curves,
SHAP beeswarm.

Run: python -m ml.error_analysis   (writes reports/*.png + reports/metrics.md)
"""

import asyncio
import re
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from ml.traces import HEX_RE, NUM_RE

BGL_URL = "https://raw.githubusercontent.com/logpai/loghub/master/BGL/BGL_2k.log"
DATA = Path("data/BGL_2k.log")
REPORTS = Path("reports")
MIN_CLUSTER_SIZE = 5
SEED = 42


def load_bgl() -> pd.DataFrame:
    """BGL alert lines: label, component, severity, normalized message."""
    if not DATA.exists():
        DATA.parent.mkdir(exist_ok=True)
        urllib.request.urlretrieve(BGL_URL, DATA)
    rows = []
    for line in DATA.read_text(errors="replace").splitlines():
        parts = line.split(maxsplit=9)
        if len(parts) < 10 or parts[0] == "-":
            continue  # keep alert lines only — this module is about errors
        label, component, severity, msg = parts[0], parts[7], parts[8], parts[9]
        norm = NUM_RE.sub("N", HEX_RE.sub("0x?", msg))
        norm = re.sub(r"\S*/\S+", "PATH", norm)  # collapse file paths
        rows.append({"label": label, "component": component, "severity": severity, "message": norm})
    return pd.DataFrame(rows)


async def load_own_errors() -> pd.DataFrame:
    from sqlalchemy import text

    from app.db import SessionLocal

    async with SessionLocal() as session:
        rows = (
            await session.execute(text("SELECT exception_type, normalized_trace FROM errors"))
        ).all()
    return pd.DataFrame(
        {
            "label": [r.exception_type for r in rows],
            "component": "PYTHON",
            "severity": "ERROR",
            "message": [r.normalized_trace for r in rows],
        }
    )


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Cheap features for routing — no embedding needed at inference time."""
    feats = pd.DataFrame(index=df.index)
    feats["msg_len"] = df.message.str.len()
    feats["word_count"] = df.message.str.split().str.len()
    feats["num_placeholders"] = df.message.str.count("N")
    feats["has_hex"] = df.message.str.contains("0x", regex=False).astype(int)
    feats["has_path"] = df.message.str.contains("PATH", regex=False).astype(int)
    feats["upper_fraction"] = df.message.apply(
        lambda m: sum(c.isupper() for c in m) / max(len(m), 1)
    )
    for col in ("component", "severity"):
        for val in df[col].value_counts().index[:5]:
            feats[f"{col}={val}"] = (df[col] == val).astype(int)
    return feats


def main() -> None:
    # heavy analysis deps stay function-local so importing this module (tests,
    # CI) doesn't require the full ML stack
    import hdbscan
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import shap
    from sklearn.decomposition import PCA
    from sklearn.metrics import (
        average_precision_score,
        classification_report,
        confusion_matrix,
        precision_recall_curve,
    )
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from xgboost import XGBClassifier

    REPORTS.mkdir(exist_ok=True)
    df = pd.concat([load_bgl(), asyncio.run(load_own_errors())], ignore_index=True)
    print(f"{len(df)} error records ({df.label.nunique()} raw labels)")

    from ml.embedder import embed

    X = np.asarray(embed(df.message.tolist()), dtype=np.float64)

    # --- clustering ---
    clusterer = hdbscan.HDBSCAN(min_cluster_size=MIN_CLUSTER_SIZE, metric="euclidean")
    df["cluster"] = clusterer.fit_predict(X)
    n_clusters = df.cluster.max() + 1
    noise_fraction = float((df.cluster == -1).mean())
    # DBCV — the density-based validity index (silhouette is wrong for HDBSCAN)
    dbcv = float(hdbscan.validity.validity_index(X, df.cluster.to_numpy()))
    print(f"clusters={n_clusters} noise_fraction={noise_fraction:.2f} DBCV={dbcv:.3f}")

    coords = PCA(n_components=2, random_state=SEED).fit_transform(X)
    plt.figure(figsize=(8, 6))
    plt.scatter(*coords.T, c=df.cluster, cmap="tab10", s=18)
    plt.title(
        f"Error clusters (HDBSCAN, n={n_clusters}, noise={noise_fraction:.0%}, DBCV={dbcv:.2f})"
    )
    plt.tight_layout()
    plt.savefig(REPORTS / "cluster_map.png", dpi=120)
    plt.close()

    # cluster <-> raw label agreement table (sanity, not a metric)
    crosstab = pd.crosstab(df.cluster, df.label)

    # --- routing classifier (non-noise points only) ---
    mask = df.cluster >= 0
    feats, y = engineer_features(df[mask]).reset_index(drop=True), df.cluster[mask].to_numpy()
    # remap cluster ids to 0..k-1 for xgboost
    classes, y = np.unique(y, return_inverse=True)

    n_splits = max(2, min(5, np.bincount(y).min()))
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=SEED)
    model = XGBClassifier(
        n_estimators=200, max_depth=4, learning_rate=0.1, random_state=SEED, verbosity=0
    )
    proba = cross_val_predict(model, feats, y, cv=cv, method="predict_proba")
    pred = proba.argmax(axis=1)
    report = classification_report(y, pred, zero_division=0)
    print(report)

    cm = confusion_matrix(y, pred)
    plt.figure(figsize=(7, 6))
    plt.imshow(cm, cmap="Blues")
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            plt.text(j, i, cm[i, j], ha="center", va="center", fontsize=8)
    plt.xlabel("predicted cluster")
    plt.ylabel("true cluster")
    plt.title(f"Confusion matrix ({n_splits}-fold CV predictions)")
    plt.tight_layout()
    plt.savefig(REPORTS / "confusion_matrix.png", dpi=120)
    plt.close()

    plt.figure(figsize=(8, 6))
    for c in range(len(classes)):
        y_bin = (y == c).astype(int)
        prec, rec, _ = precision_recall_curve(y_bin, proba[:, c])
        ap = average_precision_score(y_bin, proba[:, c])
        plt.plot(rec, prec, label=f"cluster {classes[c]} (AP={ap:.2f}, n={y_bin.sum()})")
    plt.xlabel("recall")
    plt.ylabel("precision")
    plt.title("Per-cluster precision-recall (one-vs-rest)")
    plt.legend(fontsize=8)
    plt.tight_layout()
    plt.savefig(REPORTS / "pr_curves.png", dpi=120)
    plt.close()

    # --- SHAP explainability (model fit on all routed data) ---
    model.fit(feats, y)
    explainer = shap.TreeExplainer(model)
    shap_values = explainer.shap_values(feats)
    plt.figure()
    # multiclass -> list of arrays; aggregate |shap| across classes for the beeswarm
    sv = (
        np.abs(np.array(shap_values)).mean(axis=0) if isinstance(shap_values, list) else shap_values
    )
    shap.summary_plot(sv if sv.ndim == 2 else sv.mean(axis=2), feats, show=False)
    plt.tight_layout()
    plt.savefig(REPORTS / "shap_beeswarm.png", dpi=120)
    plt.close()

    (REPORTS / "metrics.md").write_text(
        f"""# Error clustering & routing report

- records: {len(df)} (BGL alerts + own errors)
- HDBSCAN: {n_clusters} clusters, noise_fraction {noise_fraction:.2f}, **DBCV {dbcv:.3f}**
  (DBCV, not silhouette — silhouette assumes convex clusters and misleads on density-based ones)
- Router: XGBoost on engineered features, {n_splits}-fold StratifiedKFold

## Classification report (CV predictions)
```
{report}
```

## Cluster vs raw BGL label
```
{crosstab.to_string()}
```

![clusters](cluster_map.png)
![confusion](confusion_matrix.png)
![pr](pr_curves.png)
![shap](shap_beeswarm.png)
"""
    )
    print(f"reports written to {REPORTS}/")


if __name__ == "__main__":
    main()
