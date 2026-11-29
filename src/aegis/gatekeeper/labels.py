"""Eğitim etiketleri (#109): değerlendirme etiketleri (D1) değişmeden, yalnızca eğitimde kullanılan
alternatif `buggy` / `fixed_at` ve örnek ağırlıkları.

Üç biçim:

- `szz`: D1'in kendi etiketleri (mevcut davranış).
- `subject`: yalnızca başlığında düzeltme anahtar kelimesi geçen fix'lerin SZZ eşlemeleri pozitif
  sayılır (`fix_subject_only`; elle kontrolde SZZ doğruluğunu artırıyor). Diğer pozitifler
  eğitimde negatif olur.
- `weighted`: etiketler `szz` ile aynı; pozitiflerin ağırlığı, onları suçlayan fix'lerin kaç commit
  suçladığına göre azalır: `ağırlık = max_fix 1 / (fix'in suçladığı commit sayısı)`. Çok commit
  suçlayan fix'ler daha gürültülüdür.

Etiketler `labels_as_of` ile aynı zaman kuralına uyar: `fixed_at` değiştirilir, `buggy` her bölmede
yeniden hesaplanır.
"""

from pathlib import Path
from typing import Literal

import polars as pl

from aegis.config import MiningConfig
from aegis.mining.fixes import FixClassifier

TrainingLabels = Literal["szz", "subject", "weighted"]
TRAINING_LABELS: tuple[TrainingLabels, ...] = ("szz", "subject", "weighted")


def training_labels(
    data_dir: Path, mode: TrainingLabels, config: MiningConfig | None = None
) -> pl.DataFrame:
    """Bir reponun commit'leri için (`sha`, `fixed_at`, `weight`): eğitimde kullanılacak etiketler.

    Tabloda yalnızca SZZ'nin suçladığı commit'ler vardır; diğerleri her biçimde negatiftir.
    """
    szz = pl.read_parquet(data_dir / "szz.parquet").select("fix_sha", "inducing_sha", "fix_date")
    pairs = szz.unique(["fix_sha", "inducing_sha"])
    if mode == "subject":
        strict = FixClassifier(
            (config or MiningConfig()).model_copy(update={"fix_subject_only": True})
        )
        commits = pl.read_parquet(data_dir / "commits.parquet").select("sha", "message", "is_merge")
        keep = [
            sha
            for sha, message, merge in commits.filter(
                pl.col("sha").is_in(pairs["fix_sha"].unique().implode())
            ).iter_rows()
            if strict.classify(message or "", is_merge=bool(merge)).is_fix
        ]
        pairs = pairs.filter(pl.col("fix_sha").is_in(pl.Series(keep, dtype=pl.String).implode()))
    blamed = pairs.group_by("fix_sha").agg(pl.len().alias("blamed"))
    return (
        pairs.join(blamed, on="fix_sha")
        .group_by("inducing_sha")
        .agg(
            pl.col("fix_date").min().alias("fixed_at"),
            (1.0 / pl.col("blamed")).max().alias("weight"),
        )
        .with_columns(pl.col("weight") if mode == "weighted" else pl.lit(1.0).alias("weight"))
        .rename({"inducing_sha": "sha"})
    )


def apply_training_labels(rows: pl.DataFrame, labels: pl.DataFrame) -> pl.DataFrame:
    """D1 satırlarının `fixed_at` / `buggy` değerlerini eğitim etiketleriyle değiştirir.

    `weight` sütunu eklenir.

    Negatiflerin ağırlığı 1'dir. Dönen tablo yalnızca eğitim ve doğrulama içindir; ölçüm D1'in
    kendi etiketleriyle yapılır.
    """
    return (
        rows.drop("fixed_at", "weight", strict=False)
        .join(labels.select("sha", "fixed_at", "weight"), on="sha", how="left")
        .with_columns(
            pl.col("fixed_at").is_not_null().alias("buggy"),
            pl.col("weight").fill_null(1.0),
        )
    )
