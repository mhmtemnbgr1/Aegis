"""Daha çok repoyla genel model (#110): yeni repolar için kullanılan repolar arası modelin havuzu.

Genel model, hedef repoyu hiç görmeden diğer repolarla eğitilir (leave-one-repo-out). İki havuz:

- **(a) D1:** diğer 5 D1 reposu (mevcut genel model),
- **(b) D1 + ek repolar:** diğer 5 D1 reposu ve `.aegis/extra` altında taranan ek repolar. Ek
  repolar D1'e girmez; yalnızca eğitim havuzuna eklenir (`aegis dataset --data .aegis/extra
  --out .aegis/extra/pool.parquet`).

Model LR (tam + hafıza), tek tohum. İki ölçüm, ikisi de D1'in kendi test kümeleriyle:

1. **Commit düzeyi:** hedef reponun `time_split` test kümesi (`cross_split`; `docs/results.md` §3
   ile aynı): ROC-AUC, PR-AUC, Recall@%20 efor.
2. **PR düzeyi:** RQ1'in 25 penceresi; model yalnızca pencereden (tampon dahil) önceki commit'lerle
   eğitilir; yakalanan hatalı PR oranı (%10/%20/%40 LLM payı).

Karşılaştırma eşleştirilmiş Wilcoxon (repolar ya da pencereler), Holm düzeltmeli.

Kullanım:
    uv run python eval/general_model.py      # → eval/reports/general-model.json ve .md
"""

import json
import sys
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np
import polars as pl
from scipy.stats import wilcoxon

sys.path.insert(0, str(Path(__file__).parent))
import rq1_curve as rc  # noqa: E402

from aegis.config import TrainingConfig  # noqa: E402
from aegis.gatekeeper.calibration import pr_score  # noqa: E402
from aegis.gatekeeper.model import MEMORY_FEATURES, train_model  # noqa: E402
from aegis.gatekeeper.split import cross_split, rolling_windows, split_before  # noqa: E402

DATA, EXTRA, OUT = Path(".aegis/data"), Path(".aegis/extra"), Path("eval/reports")
SHARES = (0.1, 0.2, 0.4)
METRICS = (("roc_auc", "ROC-AUC"), ("pr_auc", "PR-AUC"), ("recall_at_20_effort", "Recall@%20 efor"))
POOLS = {"d1": "(a) D1 (diğer 5 repo)", "extra": "(b) D1 + ek repolar"}


def pool_stats(pool: pl.DataFrame) -> list[dict[str, Any]]:
    counts = (
        pool.group_by("repo").agg(pl.len().alias("commits"), pl.col("buggy").sum()).sort("repo")
    )
    return [
        {"repo": repo, "commits": int(n), "positives": int(pos)}
        for repo, n, pos in counts.iter_rows()
    ]


def commit_level(d1: pl.DataFrame, pool: pl.DataFrame) -> list[dict[str, Any]]:
    cfg = TrainingConfig()
    rows = []
    for target in sorted(set(d1["repo"])):
        record: dict[str, Any] = {"repo": target}
        for name, frame in (("d1", d1), ("extra", pl.concat([d1, pool]))):
            split = cross_split(frame, target, cfg)
            model = train_model(split, "lr", features=MEMORY_FEATURES)
            record[name] = {k: model.test[k] for k, _ in METRICS}
            record[name]["train_rows"] = split.train.height
        rows.append(record)
        print(f"{target}: commit düzeyi", file=sys.stderr)
    return rows


def pr_level(d1: pl.DataFrame, pool: pl.DataFrame, prs: pl.DataFrame) -> list[dict[str, Any]]:
    cfg = TrainingConfig()
    records = []
    for target in sorted(set(prs["repo"])):
        target_prs = prs.filter(pl.col("repo") == target)
        if target_prs.height < rc.MIN_PRS:
            continue
        own = d1.filter(pl.col("repo") == target)
        others = d1.filter(pl.col("repo") != target)
        for w, (start, end) in enumerate(rolling_windows(target_prs, 5, 0.5)):
            test = target_prs.filter((pl.col("as_of") >= start) & (pl.col("as_of") < end))
            y = test["buggy"].to_numpy()
            needed = {s for c in test["commits"] for s in c}
            rows = own.filter(pl.col("sha").is_in(pl.Series(sorted(needed)).implode()))
            record: dict[str, Any] = {"repo": target, "window": w, "n": test.height}
            for name, frame in (("d1", others), ("extra", pl.concat([others, pool]))):
                model = train_model(split_before(frame, start, cfg), "lr", features=MEMORY_FEATURES)
                prob = dict(zip(rows["sha"], model.predict_proba(rows), strict=True))
                score = np.array([pr_score([prob[s] for s in c]) for c in test["commits"]])
                record[name] = {"curve": rc.curve(y, score)}
            records.append(record)
            print(f"{target} pencere {w}: {test.height} PR", file=sys.stderr)
    return records


def holm(ps: list[float]) -> list[float]:
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = running
    return out


def _p(diff: list[float]) -> float:
    return float(wilcoxon(diff).pvalue) if any(diff) else 1.0


def num(x: float, digits: int = 3) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def pct(x: float) -> str:
    return f"%{100 * x:.1f}".replace(".", ",")


def report(data: dict[str, Any]) -> list[str]:
    stats, commits, windows = data["pool"], data["commit"], data["pr"]
    total = sum(s["positives"] for s in stats)
    out = [
        f"**Ek repolar** (yalnızca genel modelin eğitim havuzu; D1'e girmez; {total} bug-inducing "
        "commit):",
        "",
        "| Repo | Commit | Bug-inducing |",
        "| --- | --- | --- |",
        *(
            f"| {s['repo']} | {s['commits']:,} | {s['positives']:,} |".replace(",", ".")
            for s in stats
        ),
        "",
    ]
    rows: list[tuple[str, float, float, float]] = []
    for key, title in METRICS:
        a = [r["d1"][key] for r in commits]
        b = [r["extra"][key] for r in commits]
        rows.append(
            (
                title + " (commit, 6 repo)",
                mean(a),
                mean(b),
                _p([y - x for x, y in zip(a, b, strict=True)]),
            )
        )
    for s in SHARES:
        i = rc.SHARES.index(s)
        a = [r["d1"]["curve"][i] for r in windows]
        b = [r["extra"]["curve"][i] for r in windows]
        rows.append(
            (f"Yakalanan hatalı PR, %{100 * s:.0f} LLM ({len(windows)} pencere)", mean(a), mean(b),
             _p([y - x for x, y in zip(a, b, strict=True)]))
        )  # fmt: skip
    adjusted = holm([r[3] for r in rows])
    out += [
        f"| Ölçü | {POOLS['d1']} | {POOLS['extra']} | Fark | Wilcoxon p (Holm) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for (title, a, b, _), p in zip(rows, adjusted, strict=True):
        is_pct = title.startswith("Yakalanan") or title.startswith("Recall")
        fa, fb = (pct(a), pct(b)) if is_pct else (num(a), num(b))
        diff = (
            f"{100 * (b - a):+.1f} puan".replace(".", ",")
            if is_pct
            else f"{b - a:+.3f}".replace(".", ",")
        )
        out.append(f"| {title} | {fa} | {fb} | {diff} | {num(p, 2)} |")
    return out


def main() -> None:
    d1 = pl.read_parquet(DATA / "d1.parquet")
    prs = pl.read_parquet(DATA / "d1-pr.parquet")
    pool = pl.read_parquet(EXTRA / "pool.parquet").select(d1.columns)
    pool = pool.filter(~pl.col("repo").is_in(pl.Series(sorted(set(d1["repo"]))).implode()))
    data = {
        "pool": pool_stats(pool),
        "commit": commit_level(d1, pool),
        "pr": pr_level(d1, pool, prs),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "general-model.json").write_text(json.dumps(data, indent=1, default=str), "utf-8")
    text = "\n".join(report(data)) + "\n"
    (OUT / "general-model.md").write_text(text, "utf-8")
    print(text)


if __name__ == "__main__":
    main()
