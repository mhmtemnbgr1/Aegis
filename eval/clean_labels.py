"""Temiz etiketle ve güven ağırlıklı eğitim (#109): üç eğitim biçimi yan yana.

Eğitim biçimleri (`aegis.gatekeeper.labels`): `szz` (mevcut), `subject` (yalnızca başlığında
düzeltme anahtar kelimesi geçen fix'lerin SZZ eşlemeleri pozitif), `weighted` (pozitif ağırlığı,
fix'in suçladığı commit sayısıyla azalır). Model her yerde LR (tam + hafıza), tek tohum.

İki ölçüm:

1. **RQ1 pencereleri:** `eval/rq1_curve.py`'nin aynı 25 penceresi (5 repo × 5); model yalnızca
   pencereden önceki commit'lerle eğitilir, ölçüm D1'in kendi (SZZ) etiketleriyle yapılır.
2. **Doğrulanmış set:** elle kontrol edilmiş commit'ler (`dogrulanmis.csv` #108, `szz-kontrol.csv`
   #9, `d2-kontrol.csv` #69). Her repo, yalnızca diğer 5 repoyla eğitilmiş modelle puanlanır
   (repolar arası; hedef reponun etiketleri eğitime girmez). Gruplar: gerçekten hatalı (`buggy`),
   SZZ'nin hatalı dediği ama eşlemesi yanlış çıkan (`szz_false`) ve temiz (`clean`) commit'ler.
   Ölçü: ROC-AUC ve ortalama skor farkı, 10.000 tekrarlı bootstrap ile %95 GA.

Kullanım:
    uv run python eval/clean_labels.py      # → eval/reports/clean-labels.json ve .md
"""

import csv
import json
import sys
from datetime import timedelta
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np
import polars as pl
from scipy.stats import wilcoxon
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).parent))
import rq1_curve as rc  # noqa: E402

from aegis.config import TrainingConfig  # noqa: E402
from aegis.gatekeeper.labels import (  # noqa: E402
    TRAINING_LABELS,
    apply_training_labels,
    training_labels,
)
from aegis.gatekeeper.model import MEMORY_FEATURES, train_model  # noqa: E402
from aegis.gatekeeper.split import rolling_windows, split_before  # noqa: E402

DATA, LABELS, OUT = Path(".aegis/data"), Path("eval/labels"), Path("eval/reports")
SHARES = (0.1, 0.2, 0.4)
BOOT, SEED = 10_000, 2026
TITLES = {
    "szz": "Mevcut (SZZ)",
    "subject": "Temiz etiket (başlık kuralı)",
    "weighted": "Güven ağırlıklı",
}


def variants(d1: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """Eğitim biçimi → D1 satırları (eğitim etiketleriyle)."""
    out: dict[str, pl.DataFrame] = {}
    for mode in TRAINING_LABELS:
        parts = []
        for repo in sorted(set(d1["repo"])):
            rows = d1.filter(pl.col("repo") == repo)
            parts.append(apply_training_labels(rows, training_labels(DATA / repo, mode)))
        out[mode] = pl.concat(parts)
    return out


# --- 1. RQ1 pencereleri -----------------------------------------------------------------------
def windows(frames: dict[str, pl.DataFrame], prs: pl.DataFrame) -> list[dict[str, Any]]:
    cfg = TrainingConfig()
    records = []
    for repo in sorted(set(prs["repo"])):
        repo_prs = prs.filter(pl.col("repo") == repo)
        if repo_prs.height < rc.MIN_PRS:
            continue
        for w, (start, end) in enumerate(rolling_windows(repo_prs, 5, 0.5)):
            test = repo_prs.filter((pl.col("as_of") >= start) & (pl.col("as_of") < end))
            y = test["buggy"].to_numpy()
            record: dict[str, Any] = {
                "repo": repo,
                "window": w,
                "n": test.height,
                "pos": int(y.sum()),
            }
            for mode, frame in frames.items():
                commits = frame.filter(pl.col("repo") == repo)
                (score,) = rc.model_scores("lr+m", commits, start, cfg, [test])
                split = split_before(commits, start, cfg)
                record[mode] = {
                    "curve": rc.curve(y, score),
                    "train_pos": int(split.train["buggy"].sum()),
                }
            records.append(record)
            print(f"{repo} pencere {w}: {test.height} PR", file=sys.stderr)
    return records


# --- 2. Doğrulanmış set -----------------------------------------------------------------------
def _rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.open(encoding="utf-8-sig"))) if path.is_file() else []


def verified(d1: pl.DataFrame) -> pl.DataFrame:
    """(repo, sha, group, source): elle kontrol edilmiş commit'ler; çelişen kayıtlar çıkarılır."""
    found: list[tuple[str, str, str, str]] = []
    for r in _rows(LABELS / "dogrulanmis.csv"):
        group = {
            ("szz", "dogru"): "buggy",
            ("szz", "kismen"): "buggy",
            ("szz", "yanlis"): "szz_false",
            ("clean", "temiz"): "clean",
            ("clean", "hatali"): "buggy",
        }.get((r["kind"], r["answer"]))
        if group:
            found.append((r["repo"], r["sha"], group, "#108"))
    repo_of = {
        (r["fix_sha"], r["inducing_sha"]): r["repo"] for r in _rows(LABELS / "szz-sample.csv")
    }
    for r in _rows(LABELS / "szz-kontrol.csv"):
        group = {"evet": "buggy", "hayir": "szz_false"}.get(r["correct"])
        repo = repo_of.get((r["fix_sha"], r["inducing_sha"]))
        if group and repo:
            found.append((repo, r["inducing_sha"], group, "#9"))
    for r in _rows(LABELS / "d2-kontrol.csv"):
        group = {
            ("buggy", "dogru"): "buggy",
            ("buggy", "kismen"): "buggy",
            ("buggy", "yanlis"): "szz_false",
            ("clean", "temiz"): "clean",
            ("clean", "hatali"): "buggy",
        }.get((r["label"], r["answer"]))
        if group:
            found.append((r["repo"], r["sha"], group, "#69"))
    frame = pl.DataFrame(found, schema=["repo", "sha", "group", "source"], orient="row")
    groups = frame.group_by("repo", "sha").agg(pl.col("group").n_unique().alias("k"))
    keep = groups.filter(pl.col("k") == 1).select("repo", "sha")
    return (
        frame.join(keep, on=["repo", "sha"])
        .unique(["repo", "sha"], keep="first")
        .join(d1.select("repo", "sha"), on=["repo", "sha"])  # yalnızca D1'deki commit'ler
        .sort("repo", "sha")
    )


def cross_scores(frame: pl.DataFrame, targets: pl.DataFrame) -> np.ndarray:
    """Her hedef commit, kendi reposu hariç tutularak eğitilmiş LR (tam + hafıza) ile puanlanır."""
    cfg = TrainingConfig()
    scores = np.zeros(targets.height)
    for repo in sorted(set(targets["repo"])):
        others = frame.filter(pl.col("repo") != repo)
        start = others["as_of"].max() + timedelta(days=cfg.label_delay_days + 1)  # type: ignore[operator]
        model = train_model(split_before(others, start, cfg), "lr", features=MEMORY_FEATURES)
        rows = frame.filter(
            (pl.col("repo") == repo) & pl.col("sha").is_in(targets["sha"].implode())
        )
        prob = dict(zip(rows["sha"], model.predict_proba(rows), strict=True))
        for i, (r, sha) in enumerate(targets.select("repo", "sha").iter_rows()):
            if r == repo:
                scores[i] = prob[sha]
    return scores


def separation(scores: dict[str, np.ndarray], groups: np.ndarray) -> dict[str, Any]:
    """Biçim başına AUC ve skor farkı; `szz` ile farklar aynı bootstrap örnekleriyle."""
    rng = np.random.default_rng(SEED)
    out: dict[str, Any] = {
        "n": {g: int((groups == g).sum()) for g in ("buggy", "szz_false", "clean")}
    }
    for neg in ("szz_false", "clean"):
        pos_i, neg_i = np.flatnonzero(groups == "buggy"), np.flatnonzero(groups == neg)
        boots = [
            np.concatenate([rng.choice(pos_i, pos_i.size), rng.choice(neg_i, neg_i.size)])
            for _ in range(BOOT)
        ]
        y_of = lambda idx: (groups[idx] == "buggy").astype(int)  # noqa: E731
        result: dict[str, Any] = {}
        draws: dict[str, np.ndarray] = {}
        for mode, s in scores.items():
            auc = float(roc_auc_score(y_of(np.r_[pos_i, neg_i]), s[np.r_[pos_i, neg_i]]))
            gap = float(s[pos_i].mean() - s[neg_i].mean())
            draws[mode] = np.array([roc_auc_score(y_of(b), s[b]) for b in boots])
            result[mode] = {
                "auc": auc,
                "auc_ci": [
                    float(np.percentile(draws[mode], 2.5)),
                    float(np.percentile(draws[mode], 97.5)),
                ],
                "gap": gap,
            }
        for mode in scores:
            if mode != "szz":
                diff = draws[mode] - draws["szz"]
                result[mode]["auc_diff"] = float(result[mode]["auc"] - result["szz"]["auc"])
                result[mode]["auc_diff_ci"] = [
                    float(np.percentile(diff, 2.5)),
                    float(np.percentile(diff, 97.5)),
                ]
        out[neg] = result
    return out


# --- Rapor ------------------------------------------------------------------------------------
def pct(x: float) -> str:
    return f"%{100 * x:.1f}".replace(".", ",")


def num(x: float) -> str:
    return f"{x:.3f}".replace(".", ",")


def report(data: dict[str, Any]) -> list[str]:
    records, sep = data["windows"], data["verified"]
    out = [
        f"**RQ1 pencereleri** ({len(records)} pencere; ölçüm D1'in SZZ etiketleriyle; LR tam + "
        "hafıza). Hücre: yakalanan hatalı PR oranı, pencere ortalaması; fark `szz`'ye göre, "
        "Wilcoxon p:",
        "",
        "| Eğitim | Eğitimde pozitif (ort.) | "
        + " | ".join(f"%{100 * s:.0f} LLM" for s in SHARES)
        + " |",
        "| --- | --- |" + " --- |" * len(SHARES),
    ]
    for mode in TRAINING_LABELS:
        cells = []
        for s in SHARES:
            i = rc.SHARES.index(s)
            vals = [r[mode]["curve"][i] for r in records]
            cell = pct(mean(vals))
            if mode != "szz":
                base = [r["szz"]["curve"][i] for r in records]
                d = [a - b for a, b in zip(vals, base, strict=True)]
                p = wilcoxon(d).pvalue if any(d) else 1.0
                cell += f" ({100 * mean(d):+.1f}; p {p:.2f})".replace(".", ",")
            cells.append(cell)
        train_pos = mean(r[mode]["train_pos"] for r in records)
        out.append(f"| {TITLES[mode]} | {train_pos:.0f} | " + " | ".join(cells) + " |")
    n = sep["n"]
    out += [
        "",
        f"**Doğrulanmış set** ({n['buggy']} gerçekten hatalı, {n['szz_false']} SZZ'nin yanlış "
        f"hatalı dediği, {n['clean']} temiz commit; repolar arası model; %95 bootstrap GA):",
        "",
        "| Eğitim | AUC: hatalı – SZZ yanlış | Fark (`szz`'ye göre) | AUC: hatalı – temiz | "
        "Fark (`szz`'ye göre) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for mode in TRAINING_LABELS:
        cells = []
        for neg in ("szz_false", "clean"):
            r = sep[neg][mode]
            cells.append(f"{num(r['auc'])} [{num(r['auc_ci'][0])}; {num(r['auc_ci'][1])}]")
            if mode == "szz":
                cells.append("–")
            else:
                lo, hi = r["auc_diff_ci"]
                cells.append(f"{r['auc_diff']:+.3f} [{lo:+.3f}; {hi:+.3f}]".replace(".", ","))
        out.append(f"| {TITLES[mode]} | " + " | ".join(cells) + " |")
    return out


def main() -> None:
    d1 = pl.read_parquet(DATA / "d1.parquet")
    prs = pl.read_parquet(DATA / "d1-pr.parquet")
    frames = variants(d1)
    targets = verified(d1)
    groups = targets["group"].to_numpy()
    scores = {mode: cross_scores(frame, targets) for mode, frame in frames.items()}
    data = {
        "windows": windows(frames, prs),
        "verified": separation(scores, groups),
        "verified_rows": targets.with_columns(
            *(pl.Series(f"score_{m}", s) for m, s in scores.items())
        ).to_dicts(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "clean-labels.json").write_text(json.dumps(data, indent=1, default=str), "utf-8")
    text = "\n".join(report(data)) + "\n"
    (OUT / "clean-labels.md").write_text(text, "utf-8")
    print(text)


if __name__ == "__main__":
    main()
