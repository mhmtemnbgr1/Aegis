"""Sonuç belgesi: tüm sonuçları tek yerde toplar (#53) → `docs/results.md`.

Girdiler (önce üretilmiş olmalı):
- `.aegis/data/d1.json`, `d1.parquet`, `d1-pr.parquet` (veri),
- `eval/labels/szz-kontrol.csv`, `fix-kontrol.csv` (etiket kalitesi),
- `eval/reports/train-<repo>-none.json` ve `...-none-cross.json` (`aegis train`, repo içi / repolar arası),
- `eval/reports/rq1/curves.json` (`eval/rq1_curve.py`),
- `eval/reports/retrieval.json` (`eval/retrieval_eval.py`),
- `eval/reports/clean-labels.json` (`eval/clean_labels.py`; eğitim etiketleri, bölüm 9),
- `eval/reports/general-model.json` (`eval/general_model.py`; genel model havuzu, bölüm 10),
- `eval/results/rq1-triage/<model>/summary.md` ve `eval/results/rq2{,-szz}/<model>/summary.md`
  (`eval/rq1_triage.py ozet`, `eval/rq2.py ozet`; LLM'li deneyler, bölüm 7–8).

İstatistik: güven aralıkları birimler (repo × pencere ya da sorgu) üzerinden 10.000 tekrarlı
yüzdelik bootstrap ile; eşleştirilmiş karşılaştırmalar Wilcoxon işaretli sıra testi, etki büyüklüğü
eşleştirilmiş rank-biserial korelasyon (r), çoklu karşılaştırmalar her tabloda Holm düzeltmesi.

Kullanım:
    uv run python eval/results.py
"""

import csv
import json
import math
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

import numpy as np
import polars as pl
from rq1_curve import SAFETY_SELECTION_NOTE, best_safety_rule, safety_rows  # aynı klasördeki betik
from scipy.stats import rankdata, wilcoxon

DATA, REPORTS, LABELS = Path(".aegis/data"), Path("eval/reports"), Path("eval/labels")
OUT = Path("docs/results.md")
RESULTS = Path("eval/results")
TRIAGE_MODEL, REVIEW_MODEL = "qwen2.5-coder:1.5b", "qwen2.5-coder:7b"
SECOND_MODEL = "llama3.1:8b"
RNG = np.random.default_rng(2026)
BOOT = 10_000


def ci(values: list[float]) -> tuple[float, float, float]:
    """(ortalama, %2,5, %97,5) yüzdelik bootstrap."""
    x = np.asarray([v for v in values if not math.isnan(v)], dtype=float)
    idx = RNG.integers(0, len(x), (BOOT, len(x)))
    means = x[idx].mean(axis=1)
    return float(x.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def fmt_ci(values: list[float], pct: bool = True) -> str:
    m, lo, hi = ci(values)
    if pct:
        text = f"%{100 * m:.1f} [{100 * lo:.1f}; {100 * hi:.1f}]"
    else:
        text = f"{m:.3f} [{lo:.3f}; {hi:.3f}]"
    return text.replace(".", ",")


def paired(a: list[float], b: list[float]) -> tuple[float, float, float]:
    """(ortalama fark, Wilcoxon p, rank-biserial r)."""
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if not (math.isnan(x) or math.isnan(y))]
    d = np.array([x - y for x, y in pairs])
    nz = d[d != 0]
    if len(nz) == 0:
        return 0.0, 1.0, 0.0
    p = float(wilcoxon([x for x, _ in pairs], [y for _, y in pairs]).pvalue)
    ranks = rankdata(np.abs(nz))
    r = float((ranks[nz > 0].sum() - ranks[nz < 0].sum()) / ranks.sum())
    return float(d.mean()), p, r


def holm(ps: list[float]) -> list[float]:
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out = [0.0] * len(ps)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = running
    return out


def repo_name(slug: str) -> str:
    """`psf__black` → black; `httpie__cli` → httpie."""
    owner, name = slug.split("__", 1)
    return owner if name == "cli" else name


def p_text(p: float) -> str:
    return "< 0,001" if p < 0.001 else f"{p:.3f}".replace(".", ",")


def num(x: float, digits: int = 3) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def comparison_table(rows: list[tuple[str, list[float], list[float]]], pct: bool) -> list[str]:
    stats = [paired(a, b) for _, a, b in rows]
    adjusted = holm([s[1] for s in stats])
    unit = "puan" if pct else "MRR"
    out = [
        f"| Karşılaştırma | Ortalama fark ({unit}) | Wilcoxon p (Holm) | Etki (r) |",
        "| --- | --- | --- | --- |",
    ]
    for (name, _, _), (d, _, r), p in zip(rows, stats, adjusted, strict=True):
        diff = f"{100 * d:+.1f}" if pct else f"{d:+.3f}"
        out.append(f"| {name} | {diff.replace('.', ',')} | {p_text(p)} | {num(r, 2)} |")
    return out


def included_repos() -> set[str]:
    """D1'e alınan repolar (manifestte `included`); eşik altı repoların eski raporları sayılmaz."""
    repos = json.loads((DATA / "d1.json").read_text("utf-8"))["repos"]
    return {r["repo"] for r in repos if r.get("included", True)}


# --- Bölümler --------------------------------------------------------------------------------
def section_data() -> list[str]:
    manifest = json.loads((DATA / "d1.json").read_text("utf-8"))
    stats = [s for s in manifest["repos"] if s.get("included", True)]
    left_out = [s for s in manifest["repos"] if not s.get("included", True)]
    prs = pl.read_parquet(DATA / "d1-pr.parquet")
    pr_stats = {
        r: (h, int(b), m)
        for r, h, b, m in prs.group_by("repo")
        .agg(pl.len(), pl.col("buggy").sum(), (pl.col("style") == "merge").mean())
        .iter_rows()
    }
    out = [
        "## 1. Veri",
        "",
        "| Repo | Commit | Fix | Hatalı commit | Oran | PR | Hatalı PR | PR stili |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in sorted(stats, key=lambda s: -s["positives"]):
        n, b, merge = pr_stats.get(s["repo"], (0, 0, 0.0))
        style = "merge" if merge > 0.5 else "squash"
        counts = [
            f"{v:,}".replace(",", ".") for v in (s["commits"], s["fixes"], s["positives"], n, b)
        ]
        rate = f"%{100 * s['positive_rate']:.1f}".replace(".", ",")
        out.append(
            f"| {repo_name(s['repo'])} | {counts[0]} | {counts[1]} | {counts[2]} | {rate} | "
            f"{counts[3]} | {counts[4]} | {style} |"
        )
    total = sum(s["commits"] for s in stats)
    out += [
        "",
        f"Toplam {total:,} commit, {prs.height:,} PR. Pencere: tüm geçmiş (#13).".replace(",", "."),
    ]
    if left_out:
        names = ", ".join(f"{repo_name(s['repo'])} ({s['positives']})" for s in left_out)
        out += [
            "",
            f"{manifest['min_positives']} hatalı commit eşiğinin altında kaldığı için D1'e alınmayan "
            f"repolar: {names}. Seçim ve gerekçe: `docs/target-repos.md`.",
        ]
    return out


def _labels(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _kappa(a: list[str], b: list[str]) -> float:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] / n * cb[c] / n for c in ("evet", "hayir", "belirsiz"))
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def section_labels() -> list[str]:
    out = [
        "## 2. Etiket kalitesi (#8, #9)",
        "",
        "Son etiketler iki bağımsız öneri seti görülerek bir ekip üyesince verildi (yöntem ve "
        "sınırlamalar: `docs/mining-schema.md`, Etiket kalitesi).",
        "",
        "| Set | Karar – öneri 1 κ | Karar – öneri 2 κ | Öneri 1 – öneri 2 κ |",
        "| --- | --- | --- | --- |",
    ]
    for name, file in (
        ("SZZ eşlemeleri (50)", "szz-kontrol.csv"),
        ("Fix commit'leri (200)", "fix-kontrol.csv"),
    ):
        rows = _labels(LABELS / file)
        h = [r["correct"] for r in rows]
        o = [r["suggested_oneri1"] for r in rows]
        s = [r["suggested_oneri2"] for r in rows]
        out.append(
            f"| {name} | {num(_kappa(h, o), 2)} | {num(_kappa(h, s), 2)} | {num(_kappa(o, s), 2)} |"
        )
    szz = [r["correct"] for r in _labels(LABELS / "szz-kontrol.csv") if r["correct"] != "belirsiz"]
    correct = [1.0 if c == "evet" else 0.0 for c in szz]
    out += [
        "",
        f"- **SZZ eşleme doğruluğu:** {int(sum(correct))}/{len(correct)} = {fmt_ci(correct)} (%95 GA).",
    ]
    tune = subprocess.run(
        [sys.executable, "eval/tune_fix.py", str(LABELS / "fix-kontrol.csv")],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout.strip().splitlines()  # fmt: skip
    out += [
        "- **Fix sınıflandırıcısı** (`eval/tune_fix.py`; aynı 200 commit'te ayarlandı, iyimser):",
        "",
    ]
    out += tune
    return out


def section_models() -> list[str]:
    out = [
        "## 3. RQ1 — Risk modeli (commit düzeyi, tek zaman bölmesi)",
        "",
        "Varsayılan özellik seti (Kamei + riskli yol + test oranı + hafıza), sigmoid kalibrasyon, "
        "zaman sıralı bölme. Repolar arası: model yalnızca diğer 5 repoyla eğitilir, aynı test kümesi.",
        "",
        "| Model | Senaryo | ROC-AUC | PR-AUC | Recall@%20 efor | Brier | ECE |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for scenario, suffix in (("repo içi", ""), ("repolar arası", "-cross")):
        files = sorted(
            p for p in REPORTS.glob(f"train-*-none{suffix}.json") if "train-pr-" not in p.name
        )
        reports = [json.loads(p.read_text("utf-8")) for p in files]
        reports = [
            r
            for r in reports
            if r["repo"] in included_repos()
            and r.get("scenario", "within") == ("cross" if suffix else "within")
        ]
        for model in ("lr", "rf", "lightgbm"):
            ms = [r["models"][model]["test"] for r in reports if model in r["models"]]
            if not ms:
                continue
            cells = [
                num(mean(m[k] for m in ms))
                for k in ("roc_auc", "pr_auc", "recall_at_20_effort", "brier", "ece")
            ]
            out.append(f"| {model} | {scenario} | " + " | ".join(cells) + " |")
    out += [
        "",
        f"Ortalama {len(reports)} repo üzerinden. Repolar arası genel model repo içi modelden geri "
        "kalmıyor; hafıza sayımları (geçmiş hata kartı) repolar arasında iyi genelleşiyor.",
    ]
    return out


def section_rq1() -> list[str]:
    records = json.loads((REPORTS / "rq1" / "curves.json").read_text("utf-8"))
    shares = [round(0.05 * i, 2) for i in range(21)]
    methods = [
        m
        for m in ("lr+m", "rf+m", "lr+", "rf+", "lr", "lr+mp", "rf+mp", "heuristic")
        if m in records[0]
    ]
    labels = {
        "lr+m": "LR (tam + hafıza)", "rf+m": "RF (tam + hafıza)", "lr+": "LR (tam)", "rf+": "RF (tam)",
        "lr": "LR (Kamei)", "lr+mp": "LR (hafıza plasebosu)", "rf+mp": "RF (hafıza plasebosu)",
        "heuristic": "Sezgisel kural",
    }  # fmt: skip
    n_windows = len(records)
    out = [
        "## 4. RQ1 — Maliyet–recall eğrisi (PR düzeyi, kayan pencere)",
        "",
        f"{n_windows} birim (5 repo × 5 zaman penceresi; tqdm 61 PR ile dışarıda). Her pencerede modeller "
        "yalnızca pencereden önceki commit'lerle eğitildi; RF 5 tohum ortalaması. Hücre: yakalanan hatalı PR "
        "oranı, ortalama [%95 bootstrap GA].",
        "",
        "![Maliyet–recall eğrisi](figures/rq1-curve.svg)",
        "",
        "| Yöntem | %10 LLM | %20 LLM | %40 LLM | %60 LLM |",
        "| --- | --- | --- | --- | --- |",
    ]
    for m in methods:
        cells = [
            fmt_ci([r[m]["curve"][shares.index(s)] for r in records]) for s in (0.1, 0.2, 0.4, 0.6)
        ]
        out.append(f"| {labels[m]} | " + " | ".join(cells) + " |")
    out.append("| Rastgele | %10 | %20 | %40 | %60 |")
    out += ["", "**İşletme noktaları** (eşik önceki pencereden, ölçüm mevcut pencerede):", ""]
    out += ["| Nokta | Yöntem | Eleme (LLM'e gitmeyen) | Recall |", "| --- | --- | --- | --- |"]
    for point, title in (
        ("cost", "maliyet odaklı (hedef %60 eleme)"),
        ("safety", "güvenlik odaklı (hedef ≥ %90 recall)"),
    ):
        for m in ("lr+m", "heuristic"):
            if m not in records[0]:
                continue
            elim = [1 - r[m][point][1] for r in records]
            rec = [r[m][point][2] for r in records]
            out.append(f"| {title} | {labels[m]} | {fmt_ci(elim)} | {fmt_ci(rec)} |")
    out += [
        "",
        "**Güvenlik eşiği alternatifleri** (aynı 25 pencere; ortalama [%95 bootstrap GA]):",
        "",
        "Eşikler yalnızca geçmiş pencerelerden seçilir. 90 günlük seçenek, PR tarihinden en az "
        "90 gün önceki PR'ları kullanır ve etiketleri bu kesim tarihindeki bilgiyle belirler.",
        "",
        "| Kural | Yöntem | Eleme (LLM'e gitmeyen) | Gerçekleşen recall |",
        "| --- | --- | --- | --- |",
    ]
    rows = safety_rows(records)
    for title, m, elimination, recall in rows:
        out.append(f"| {title} | {labels[m]} | {fmt_ci(elimination)} | {fmt_ci(recall)} |")
    best = best_safety_rule(rows)
    if best:
        title, m, elimination, recall = best
        out.append(
            f"| **En iyi gözlenen: {title}** | **{labels[m]}** | "
            f"**{fmt_ci(elimination)}** | **{fmt_ci(recall)}** |"
        )
    else:
        out.append("| En iyi gözlenen | – | – | Hiçbir kural ortalama %90'a ulaşmadı |")
    out += [
        "",
        SAFETY_SELECTION_NOTE + " Güven aralığının alt sınırı %90'ın altında kalabilir; hedef "
        "her pencerede değil ortalamada tutar.",
        "",
        "Ürün çalışma anında aynı recall temelli eşik isteğe bağlıdır: `[gatekeeper] "
        'threshold_policy = "safety"` ve `safety_recall_target = 0.90`. Eşik, modelin '
        "doğrulama kümesinden (etiketleri 90 günlük tamponla bilinen commit'ler) seçilir ve PR "
        "skoruna uygulanır. PR skoru içindeki her commit'in skorundan düşük olamadığı için eşik PR "
        "düzeyinde temkinli yönde çalışır: daha çok PR gönderilir, eleme biraz azalabilir. "
        "Varsayılan `budget` politikası değişmez.",
    ]
    for share in (0.1, 0.2, 0.4):
        i = shares.index(share)
        pairs = [
            ("LR (tam + hafıza) − sezgisel", "lr+m", "heuristic"),
            ("RF (tam + hafıza) − sezgisel", "rf+m", "heuristic"),
            ("LR: hafıza − tam", "lr+m", "lr+"),
            ("RF: hafıza − tam", "rf+m", "rf+"),
            ("LR: hafıza − plasebo", "lr+m", "lr+mp"),
            ("RF: hafıza − plasebo", "rf+m", "rf+mp"),
            ("LR: plasebo − tam", "lr+mp", "lr+"),
        ]
        rows = [
            (name, [r[a]["curve"][i] for r in records], [r[b]["curve"][i] for r in records])
            for name, a, b in pairs
            if a in records[0] and b in records[0]
        ]
        out += ["", f"**Eşleştirilmiş karşılaştırmalar, %{100 * share:.0f} LLM payında:**", ""]
        out += comparison_table(rows, pct=True)
    return out


def section_rq2() -> list[str]:
    rows = json.loads((REPORTS / "retrieval.json").read_text("utf-8"))
    modes = ("hybrid", "vector", "bm25", "structural", "random")
    names = {
        "hybrid": "Hibrit (RRF)",
        "vector": "Vektör (LSA)",
        "bm25": "BM25",
        "structural": "Yapısal",
        "random": "Rastgele",
    }
    out = [
        "## 5. RQ2 (LLM'siz) — Hafıza getirme",
        "",
        f"{len(rows)} sorgu (6 repo; sorgu = SZZ'ye göre hata getiren commit, ilgili = bu hatayı sonradan "
        "düzelten fix'in fonksiyonlarını daha önce düzeltmiş kartlar; yalnızca sorgu tarihinden önceki kartlar "
        "aranır). Hücre: ortalama [%95 bootstrap GA].",
        "",
        "| Mod | Recall@1 | Recall@5 | MRR |",
        "| --- | --- | --- | --- |",
    ]
    for m in modes:
        out.append(
            f"| {names[m]} | {fmt_ci([r[m + '@1'] for r in rows])} | {fmt_ci([r[m + '@5'] for r in rows])} | "
            f"{fmt_ci([r[m] for r in rows], pct=False)} |"
        )
    out += ["", "**Hibrit ile diğer modlar (sorgu başına ters sıra):**", ""]
    out += comparison_table(
        [
            (f"hibrit − {names[m].lower()}", [r["hybrid"] for r in rows], [r[m] for r in rows])
            for m in modes[1:]
        ],
        pct=False,
    )
    return out


def section_d4() -> list[str]:
    """Gerçek PR'lardaki çalıştırmalar (Action telemetrisi, `eval/d4.py topla`)."""
    path = Path("eval/datasets/d4.jsonl")
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    prs = {(r["repo"], r["pr"]) for r in rows}
    durations = sorted(r["duration_seconds"] for r in rows)
    p95 = durations[min(len(durations) - 1, math.ceil(0.95 * len(durations)) - 1)]
    status = Counter(r["status"] for r in rows)
    band = Counter(r["risk_band"] for r in rows)
    repos = Counter(r["repo"] for r in rows)
    with_findings = sum(1 for r in rows if r["findings"])
    up = sum(r["thumbs_up"] for r in {(r["repo"], r["pr"]): r for r in rows}.values())
    down = sum(r["thumbs_down"] for r in {(r["repo"], r["pr"]): r for r in rows}.values())
    labels = {
        "skipped-low-risk": "düşük risk, LLM'e gönderilmedi",
        "skipped-no-llm": "LLM kapalı (runner'da Ollama yok)",
        "llm-error": "LLM'e ulaşılamadı (fail-open)",
        "ok": "LLM incelemesi tamamlandı",
    }
    return [
        "## 6. Gerçek PR'larda çalıştırma (D4)",
        "",
        f"{len(rows)} Action çalıştırması, {len(prs)} PR ("
        + ", ".join(f"{repo}: {n}" for repo, n in sorted(repos.items()))
        + "). Kaynak: Action'ın yüklediği `runs.jsonl` kayıtları (`eval/d4.py`, artifact'lar 90 gün "
        "saklanır). GitHub runner'larında Ollama olmadığı için LLM incelemesi bu çalıştırmalarda "
        "yoktur; süreler gatekeeper, hafıza ve deterministik denetimleri kapsar.",
        "",
        "| Ölçü | Değer |",
        "| --- | --- |",
        *(f"| {labels.get(k, k)} | {n} |" for k, n in status.most_common()),
        f"| Risk bandı (düşük / orta / yüksek) | {band['low']} / {band['medium']} / {band['high']} |",
        f"| Süre: medyan / p95 / en uzun | {num(median(durations), 2)} / {num(p95, 2)} / "
        f"{num(durations[-1], 2)} sn |",
        f"| Bulgu üreten çalıştırma (deterministik denetimler) | {with_findings} |",
        f"| Özet yorumuna tepki (👍 / 👎) | {up} / {down} |",
        "",
        "Hiçbir çalıştırma PR'ı engellemedi"
        + (
            f"; LLM'e ulaşılamayan {status['llm-error']} çalıştırma da uyarıyla tamamlandı."
            if status["llm-error"]
            else "."
        ),
    ]


def _summary_body(path: Path, levels: int) -> list[str]:
    """Deney betiğinin `ozet` çıktısı: ilk başlık atılır, alt başlıklar `levels` seviye iner."""
    lines = path.read_text("utf-8").splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return [("#" * levels + line) if line.startswith("#") else line for line in lines]


def section_rq1_llm() -> list[str]:
    """Ucuz LLM triage (#67), `eval/rq1_triage.py ozet` çıktısından."""
    path = RESULTS / "rq1-triage" / TRIAGE_MODEL.replace(":", "_") / "summary.md"
    if not path.is_file():
        return []
    return [
        f"## 7. RQ1 — Ucuz LLM triage ({TRIAGE_MODEL})",
        "",
        "Bölüm 4'teki 25 pencerenin her birinden 50 PR örneklendi ve küçük bir yerel modele "
        '"bu PR hatalı mı" diye puanlatıldı; aynı PR\'lar aynı paylarla risk modeli ve sezgisel '
        "kuralla karşılaştırılır.",
        *_summary_body(path, 1),
    ]


def section_rq2_llm() -> list[str]:
    """LLM'li RQ2 (#36): hafıza varyantlarıyla inceleme, `eval/rq2.py ozet` çıktısından."""
    sets = [
        ("8.1. Revert seti", "rq2"),
        ("8.2. SZZ seti (gerçekçilik; temiz örnekler revert setiyle ortak)", "rq2-szz"),
    ]
    paths = [
        (title, RESULTS / folder / REVIEW_MODEL.replace(":", "_") / "summary.md")
        for title, folder in sets
    ]
    if not any(p.is_file() for _, p in paths):
        return []
    out = [
        f"## 8. RQ2 — Hafızalı LLM incelemesi ({REVIEW_MODEL})",
        "",
        "Her örnek dört varyantla incelendi: hafızasız (`none`), alakasız kartlar (`placebo`), "
        "vektör getirmesi (`vector`) ve hibrit getirme (`hybrid`). Bağlam penceresi 16.384 token "
        "(sığmayan istemlerde 32.768), sıcaklık 0. Tespit: hatalı commit'te en az bir bulgunun "
        "beklenen hatalı satıra ±3 satır yakın olması; yanlış alarm: temiz commit'te herhangi bir "
        "bulgu olması.",
    ]
    for title, path in paths:
        if path.is_file():
            out += ["", f"### {title}", *_summary_body(path, 2)]
    return out + _finding_accuracy() + _second_model() + _prompt_v3()


def _second_model() -> list[str]:
    """RQ2'nin ikinci modelle koşusu (#36), `eval/rq2.py` çıktılarından."""
    folder = RESULTS / "rq2" / SECOND_MODEL.replace(":", "_")
    compare = folder / f"compare-{REVIEW_MODEL.replace(':', '_')}-v2.md"
    if not (folder / "summary.md").is_file() or not compare.is_file():
        return []
    return [
        "",
        f"### 8.4. İkinci model ({SECOND_MODEL}, #36)",
        "",
        "Revert seti, aynı örnekler, aynı prompt (v2) ve aynı ayarlar; SZZ seti bu "
        "modelle koşulmadı.",
        *_summary_body(folder / "summary.md", 2),
        f"#### {REVIEW_MODEL} (a) ile karşılaştırma",
        *_summary_body(compare, 2),
        "",
        "**Sonuç:** Hafıza ikinci modelde de tespiti artırmadı; hibrit ve vektör "
        "varyantları hafızasız incelemeden anlamlı derecede az hata yakaladı. Plasebo da "
        "aynı düşüşü gösteriyor ve gerçek kartlarla arasında anlamlı fark yok: etki "
        "kartların içeriğinden değil, uzayan bağlamdan geliyor. Yanlış alarm da birlikte "
        "düşüyor, yani model uzun bağlamda genel olarak daha az bulgu yazıyor. Bu model "
        "da hatalı commit'leri temizlerden ayırt etmiyor: hafızasız varyantta yanlış "
        "alarm oranı tespit oranından yüksek.",
    ]


def _prompt_v3() -> list[str]:
    """Prompt v2 ve v3 karşılaştırması (#111), `eval/rq2.py karsilastir` çıktısından."""
    model = REVIEW_MODEL.replace(":", "_")
    path = RESULTS / "rq2" / f"{model}__v3" / f"compare-{model}-v2-limit120.md"
    if not path.is_file():
        return []
    return [
        "",
        "### 8.5. Prompt v3 denemesi (#111)",
        "",
        "v3, her bulgudan önce somut bir hata senaryosu ister. a = v2, b = v3.",
        *_summary_body(path, 2),
        "",
        "**Karar:** v3 yanlış alarmı azalttı, ama hafızasız varyantta tespiti de aynı "
        "ölçüde düşürdü. v3 ile de hatalı ve temiz commit'lerde benzer oranda sonuç "
        "çıkıyor; model daha iyi ayırt etmiyor, yalnızca daha az bulgu yazıyor. Bu yüzden "
        'varsayılan v2 kalır, v3 "denendi" olarak durur ve tam koşusu yapılmadı. 120 '
        "örnek küçük farkları göstermeye yetmez.",
    ]


def _finding_accuracy() -> list[str]:
    """LLM bulgularının doğruluğu (#111): revert setinin mevcut sonuçlarından, LLM'siz analiz."""
    from aegis.experiments.rq2 import VARIANTS, load_results, sample_key, score_sample
    from aegis.mining.d2 import read_d2

    path = RESULTS / "rq2" / REVIEW_MODEL.replace(":", "_") / "results.jsonl"
    d2 = Path("eval/datasets/d2.jsonl")
    if not path.is_file() or not d2.is_file():
        return []
    results = load_results(path)
    samples = read_d2(d2)
    variants = [v for v in VARIANTS if any(k[2] == v for k in results)]
    done = [
        s
        for s in samples
        if all(results.get((*sample_key(s), v), {}).get("status") == "ok" for v in variants)
    ]
    buggy = [s for s in done if s.label == "buggy"]
    clean = [s for s in done if s.label == "clean"]

    def found(s: object, v: str, threshold: float = 0.0) -> list[dict[str, object]]:
        row = results[(*sample_key(s), v)]  # type: ignore[arg-type]
        return [f for f in row["findings"] if float(f["confidence"]) >= threshold]

    def share(n: int, total: int) -> str:
        return f"{n}/{total} (%{100 * n / max(total, 1):.0f})"

    out = [
        "",
        "### 8.3. Bulgu doğruluğu (#111)",
        "",
        f"Revert setinin {len(done)} örneği ({len(buggy)} hatalı, {len(clean)} temiz; tüm "
        'varyantlarda başarılı olanlar). "Bulgu var": en az bir bulgu; "isabet": bulgulardan '
        "biri beklenen hatalı satıra ±3 satır yakın. Kaynak: `eval/results/rq2/` (LLM'siz analiz).",
        "",
        "| Varyant | Bulgu var (hatalı) | Bulgu var (temiz) | İsabet (hatalı) | Bulgu/commit "
        "(hatalı / temiz) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for v in variants:
        hit = sum(score_sample(s, found(s, v))["detected"] for s in buggy)
        out.append(
            f"| {v} | {share(sum(bool(found(s, v)) for s in buggy), len(buggy))} | "
            f"{share(sum(bool(found(s, v)) for s in clean), len(clean))} | "
            f"{share(hit, len(buggy))} | "
            f"{num(mean(len(found(s, v)) for s in buggy), 2)} / "
            f"{num(mean(len(found(s, v)) for s in clean), 2)} |"
        )
    out += [
        "",
        "**Güven eşiği** (hafızasız varyant; düşük güvenli bulgular atılır):",
        "",
        "| Güven ≥ | Bulgu var (hatalı) | Bulgu var (temiz) | İsabet (hatalı) |",
        "| --- | --- | --- | --- |",
    ]
    for t in (0.5, 0.7, 0.8, 0.9):
        hit = sum(score_sample(s, found(s, "none", t))["detected"] for s in buggy)
        out.append(
            f"| {num(t, 1)} | {share(sum(bool(found(s, 'none', t)) for s in buggy), len(buggy))} | "
            f"{share(sum(bool(found(s, 'none', t)) for s in clean), len(clean))} | "
            f"{share(hit, len(buggy))} |"
        )
    on_buggy = Counter(str(f["category"]) for s in buggy for f in found(s, "none"))
    on_clean = Counter(str(f["category"]) for s in clean for f in found(s, "none"))
    hits = Counter(
        str(f["category"])
        for s in buggy
        for f in found(s, "none")
        if score_sample(s, [f])["detected"]
    )
    out += [
        "",
        "**Kategoriye göre** (hafızasız varyant):",
        "",
        "| Kategori | Bulgu (hatalı) | Bulgu (temiz) | Hatalı satıra isabet eden |",
        "| --- | --- | --- | --- |",
        *(
            f"| {c} | {on_buggy[c]} | {on_clean[c]} | {share(hits[c], on_buggy[c])} |"
            for c, _ in (on_buggy + on_clean).most_common()
        ),
    ]
    bins = (("≤ 10", 0, 10), ("11–50", 11, 50), ("> 50", 51, 10**9))
    out += [
        "",
        "**Değişiklik boyutuna göre** (eklenen kaynak satırı; hafızasız varyant):",
        "",
        "| Eklenen satır | Bulgu var (hatalı) | Bulgu var (temiz) | İsabet (hatalı) |",
        "| --- | --- | --- | --- |",
    ]
    for title, lo, hi in bins:
        b = [s for s in buggy if lo <= s.src_added <= hi]
        c = [s for s in clean if lo <= s.src_added <= hi]
        hit = sum(score_sample(s, found(s, "none"))["detected"] for s in b)
        out.append(
            f"| {title} | {share(sum(bool(found(s, 'none')) for s in b), len(b))} | "
            f"{share(sum(bool(found(s, 'none')) for s in c), len(c))} | {share(hit, len(b))} |"
        )
    return out + [
        "",
        "**Sonuç:**",
        "",
        "- **Ayırt etme yok:** Model hatalı ve temiz commit'lerde neredeyse aynı oranda bulgu "
        "veriyor (her varyantta fark 5 puandan az). Aynı boyuttaki küçük değişikliklerde (≤ 10 "
        "satır) de fark yok. Yani bir bulgunun varlığı, commit'in hatalı olduğuna dair bilgi "
        "taşımıyor.",
        "- **İsabet oranı yanıltıcı:** Hatalı örneklerdeki bulguların ~%95'i hatalı satıra ±3 "
        "satır yakın. Ama bu örneklerin çoğu küçük (≤ 10 satır); değişen satırları gösteren hemen "
        "her bulgu isabet sayılıyor. §8.1'deki yüksek precision bu yüzden iyimser.",
        "- **Güven eşiği işe yaramıyor:** Ürünün kodunda bir güven süzgeci yok; yalnızca prompt "
        "0,5'in altındaki bulguları yazmamasını istiyor. Tablo, olası bir süzgecin etkisini "
        "sonradan hesaplıyor. Model güveni neredeyse hep 0,6–0,9 veriyor; bu yüzden 0,5 ve 0,7 "
        "satırları aynı. Eşik 0,8'e ya da 0,9'a çıkınca hatalı ve temiz commit'lerdeki bulgular "
        "birlikte azalıyor; ayırt etme düzelmiyor. Bu yüzden ürüne güven süzgeci eklenmedi.",
        "- **Yanlış alarmların türü:** Temiz commit'lerdeki bulguların en büyük kısmı "
        '`api-misuse`. Örnek başlıklar değişikliği anlatıyor ("Hata mesajı geliştirildi") ya da '
        'somut bir hata göstermiyor ("Kodun doğru çalışması için bazı düzenlemeler gerekiyor").',
        "",
        "**Karar:** Ürün hiçbir PR'ı engellemez; LLM bulguları PR yorumunda yalnızca öneri "
        "olarak görünür (check sonucu `success` ya da `neutral`). Bu sonuçlar bulguların "
        "inceleyen için ipucu olduğunu, karar ölçütü olmadığını gösteriyor. Ürünün varsayılanı "
        "prompt v2'dir; bu sorunu hedefleyen prompt v3 denemesi §8.5'te.",
    ]


def section_training_labels() -> list[str]:
    """Temiz etiketle ve güven ağırlıklı eğitim (#109), `eval/clean_labels.py` çıktısından."""
    path = REPORTS / "clean-labels.json"
    if not path.is_file():
        return []
    from clean_labels import report  # aynı klasördeki betik; sklearn yalnızca burada gerekir

    return [
        "## 9. Eğitim etiketleri (#109)",
        "",
        "Değerlendirme etiketleri (D1) aynı kalır; yalnızca eğitim etiketleri değişir. **Temiz "
        "etiket:** yalnızca başlığında düzeltme anahtar kelimesi geçen fix'lerin SZZ eşlemeleri "
        "pozitif (`fix_subject_only`). **Güven ağırlıklı:** etiketler aynı, pozitifin ağırlığı "
        "`max 1 / (fix'in suçladığı commit sayısı)`. Kaynak: `eval/clean_labels.py`.",
        "",
        *report(json.loads(path.read_text("utf-8"))),
        "",
        "Doğrulanmış set: `eval/labels/dogrulanmis.csv` (#108), `szz-kontrol.csv` (#9) ve "
        "`d2-kontrol.csv` (#69); çelişen ve D1'de olmayan commit'ler çıkarıldı. \"SZZ yanlış\": "
        "SZZ'nin hatalı dediği ama kontrol edilen eşlemesi yanlış çıkan commit (başka bir hatayı "
        "getiriyor olabilir).",
        "",
        "**Karar:** İki biçim de anlamlı bir fark getirmedi: RQ1 pencerelerinde Wilcoxon p ≥ 0,08, "
        "doğrulanmış sette AUC farklarının güven aralıkları 0'ı içeriyor. Ürünün eğitimi değişmez; "
        'iki biçim "denendi" olarak kalır (`aegis.gatekeeper.labels`). Doğrulanmış sette üç model '
        "de gerçekten hatalı commit'leri SZZ'nin yanlış hatalı dediklerinden neredeyse ayıramıyor "
        "(AUC 0,53–0,55, güven aralıkları 0,5'i içeriyor); temiz commit'lerden ayırma da zayıf "
        "(AUC ≈ 0,58). Bu, risk modelinin gerçek hatadan çok SZZ'nin suçlama eğilimini (büyük, "
        "dağınık değişiklikler) öğrendiğini düşündürüyor; doğrulanmış set küçük olduğu için bu bir "
        "gözlemdir, kanıt değil.",
    ]


def section_general_model() -> list[str]:
    """Daha çok repoyla genel model (#110), `eval/general_model.py` çıktısından."""
    path = REPORTS / "general-model.json"
    if not path.is_file():
        return []
    from general_model import report  # aynı klasördeki betik

    return [
        "## 10. Daha çok repoyla genel model (#110)",
        "",
        "Yeni bir repoda yeterli geçmiş yoksa genel model (repolar arası, hedef repoyu hiç "
        "görmeden eğitilir) kullanılır. Havuz (a) diğer 5 D1 reposu; havuz (b) bunlara ek olarak "
        "aşağıdaki 6 repo. Ölçüm her ikisinde de D1'in aynı test kümeleriyle: commit düzeyinde "
        "hedef reponun zaman sıralı test kümesi (§3 ile aynı), PR düzeyinde RQ1'in 25 penceresi "
        "(model pencereden önceki commit'lerle eğitilir). LR (tam + hafıza). Kaynak: "
        "`eval/general_model.py`.",
        "",
        *report(json.loads(path.read_text("utf-8"))),
        "",
        "**Karar:** Ek repolar genel modeli anlamlı biçimde iyileştirmedi (Holm düzeltmeli p ≥ "
        "0,38). PR-AUC 6 reponun 5'inde biraz arttı, PR düzeyindeki paylarda fark yok. Ürünün "
        "genel modeli (`models/all`) ve haftalık eğitim D1 ile kalır; ek repolar `.aegis/extra` "
        "altında yeniden üretilebilir (`aegis mine <url> --out .aegis/extra`, `aegis index`, "
        "`aegis dataset --data .aegis/extra --out .aegis/extra/pool.parquet`).",
    ]


def main() -> None:
    parts = [
        "# Sonuçlar",
        "",
        "> Bu belge `eval/results.py` ile üretilir; elle düzenlemeyin. Bölüm 1–6 LLM'siz, bölüm 7–8 "
        "yerel Ollama modeliyle koşulan deneylerdir (`docs/llm-experiments.md`); RQ4 burada yok. "
        "Yöntem ayrıntıları ve sınırlamalar `docs/architecture.md` ve `docs/mining-schema.md` içinde.",
        "",
    ]
    for section in (
        section_data,
        section_labels,
        section_models,
        section_rq1,
        section_rq2,
        section_d4,
        section_rq1_llm,
        section_rq2_llm,
        section_training_labels,
        section_general_model,
    ):
        parts += section() + [""]
    parts += [
        "## 11. Geçerlilik notları",
        "",
        "- Etiketler SZZ'ye dayanır; elle kontrolde SZZ eşlemelerinin yalnızca ~%31'i doğru çıktı. "
        "Büyütülmüş doğrulama setinde (#108) D1 pozitiflerinin %15,5'i [10,5; 22,3] eşlendiği "
        "düzeltmenin hatasını getiriyor; tersine çevrilmiş düzeltmelerin %85'i [74; 92] gerçek hata "
        "düzeltmesi. Tüm RQ1 ve RQ2 sayıları bu gürültülü etiketlere göredir. Issue etiketi, taşınan satır ve "
        "tarih süzgeçleri bu veride doğruluğu artırmadı ya da veriyi yok etti "
        "(`docs/mining-schema.md`, SZZ süzgeçleri).",
        "- Etiket kalitesi setlerini (#8, #9) tek kişi, iki öneri setini görerek etiketledi; "
        "kararların büyük çoğunluğu önerilerle aynı (`docs/mining-schema.md`).",
        "- Hafızanın vektör kolu nöral değil LSA'dır (yerel LLM kurulmadı).",
        "- Fix sınıflandırıcısı aynı 200 commit üzerinde ayarlandı; precision/recall iyimserdir.",
        "- LLM'li deneyler tek koşudur (sıcaklık 0). RQ1 triage tek modelle, RQ2 revert seti iki "
        "küçük yerel modelle (7–8 milyar parametre), SZZ seti tek modelle ölçüldü; daha büyük bir "
        "model sonuçları değiştirebilir. Hata veren koşular (RQ2'de %1'in altında) eşleştirilmiş "
        "tasarım gereği o örneğin tüm varyantlarıyla birlikte dışarıda kalır.",
        "- RQ2'nin doğrulanmış alt kümesinde (#69) revert setinin hatalı örneği yoktur; alt küme "
        "küçüktür (33–43 örnek) ve yalnızca yön gösterir.",
    ]
    OUT.write_text("\n".join(parts) + "\n", "utf-8")
    print(f"→ {OUT}")


if __name__ == "__main__":
    main()
