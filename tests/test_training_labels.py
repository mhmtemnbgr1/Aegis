"""Eğitim etiketleri ve güven ağırlıklı eğitim (#109)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from aegis.config import TrainingConfig
from aegis.gatekeeper.labels import apply_training_labels, training_labels
from aegis.gatekeeper.model import MODELS, train_model
from aegis.gatekeeper.split import time_split
from tests.test_gk_model import _d1

T0 = datetime(2023, 1, 1, tzinfo=UTC)


def _repo(tmp_path: Path) -> Path:
    """Üç fix: `f1` başlıkta düzeltme diyor ve iki commit suçluyor; `f2` yalnızca gövdede; `f3`
    başlıkta düzeltme diyor ve tek commit suçluyor."""
    pl.DataFrame(
        {
            "repo": ["r"] * 4,
            "fix_sha": ["f1", "f1", "f2", "f3"],
            "inducing_sha": ["a", "b", "c", "a"],
            "path": ["x.py"] * 4,
            "blamed_lines": [1, 1, 1, 1],
            "fix_date": [T0 + timedelta(days=d) for d in (10, 10, 20, 5)],
            "inducing_date": [T0] * 4,
        },
        schema_overrides={
            "fix_date": pl.Datetime("us", "UTC"),
            "inducing_date": pl.Datetime("us", "UTC"),
        },
    ).write_parquet(tmp_path / "szz.parquet")
    pl.DataFrame(
        {
            "sha": ["f1", "f2", "f3"],
            "message": [
                "Fix crash on empty input",
                "Refactor parser\n\nalso fixes #3",
                "fix off-by-one in loop bound",
            ],
            "is_merge": [False, False, False],
        }
    ).write_parquet(tmp_path / "commits.parquet")
    return tmp_path


def test_training_labels_modes(tmp_path: Path) -> None:
    data = _repo(tmp_path)
    szz = {r["sha"]: r for r in training_labels(data, "szz").to_dicts()}
    assert set(szz) == {"a", "b", "c"}
    assert szz["a"]["fixed_at"] == T0 + timedelta(days=5)  # en erken fix
    assert all(r["weight"] == 1.0 for r in szz.values())

    subject = {r["sha"] for r in training_labels(data, "subject").to_dicts()}
    assert subject == {"a", "b"}  # f2 başlıkta düzeltme demiyor

    weighted = {r["sha"]: r["weight"] for r in training_labels(data, "weighted").to_dicts()}
    assert weighted == {"a": 1.0, "b": 0.5, "c": 1.0}  # a: f3 tek commit suçluyor


def test_apply_training_labels_keeps_rows(tmp_path: Path) -> None:
    rows = pl.DataFrame(
        {"repo": ["r"] * 4, "sha": ["a", "b", "c", "d"], "fixed_at": [T0, T0, T0, None]},
        schema_overrides={"fixed_at": pl.Datetime("us", "UTC")},
    ).with_columns(pl.col("fixed_at").is_not_null().alias("buggy"))
    out = apply_training_labels(rows, training_labels(_repo(tmp_path), "subject"))
    assert out["sha"].to_list() == ["a", "b", "c", "d"]
    assert out["buggy"].to_list() == [True, True, False, False]
    assert out["weight"].to_list() == [1.0, 1.0, 1.0, 1.0]


@pytest.mark.parametrize("name", MODELS)
def test_weighted_training_changes_the_model(name: str) -> None:
    d1 = _d1()
    rng = np.random.default_rng(3)
    weighted = d1.with_columns(pl.Series("weight", rng.uniform(0.1, 1.0, d1.height)))
    cfg = TrainingConfig(label_delay_days=14)
    plain = train_model(time_split(d1, cfg), name, seed=1)  # type: ignore[arg-type]
    split = time_split(weighted, cfg)
    model = train_model(split, name, seed=1)  # type: ignore[arg-type]
    assert model.test["roc_auc"] > 0.6
    assert not np.allclose(plain.predict_proba(split.test), model.predict_proba(split.test))
