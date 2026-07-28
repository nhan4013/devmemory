import pytest

pd = pytest.importorskip("pandas")  # analysis deps are in the [ml] extra, absent in CI

from ml.error_analysis import engineer_features  # noqa: E402


def test_engineered_features_are_numeric_and_leak_free():
    df = pd.DataFrame(
        {
            "label": ["KERNDTLB", "APPSEV"],  # must NOT be used as a feature
            "component": ["KERNEL", "APP"],
            "severity": ["FATAL", "SEVERE"],
            "message": ["data TLB error interrupt 0x? N", "ciod: PATH failed"],
        }
    )
    feats = engineer_features(df)
    assert feats.select_dtypes(exclude="number").empty  # xgboost needs numeric
    assert not any("label" in c for c in feats.columns)  # no target leakage
    assert feats.loc[0, "has_hex"] == 1 and feats.loc[1, "has_hex"] == 0
    assert feats.loc[1, "has_path"] == 1
    assert "component=KERNEL" in feats.columns
