"""Aegis arayüzü: yerel, salt okunur web uygulaması (FR-60 – FR-63, FR-66).

`aegis dashboard` ile başlatılır; doğrudan çalıştırmak için:
`AEGIS_ROOT=<repo> streamlit run src/aegis/dashboard/app.py`. Veri `data.py`, canlı inceleme
`live.py` üzerinden gelir; bu dosya yalnızca ekranları çizer.
"""

import os
import re
import subprocess
from pathlib import Path
from typing import Any, Literal

import altair as alt
import polars as pl
import streamlit as st

from aegis.dashboard import data, live
from aegis.experiments.rq2 import VariantScore
from aegis.review import ReviewResult, ReviewStatus

ROOT = Path(os.environ.get("AEGIS_ROOT", "."))
SHARES = [i / 100 for i in range(5, 101, 5)]
DEFAULT_BUDGET = 40

# Açık ve koyu zeminde renk körlüğü ve kontrast denetiminden geçen üç renk; renk yönteme bağlıdır.
BLUE, ORANGE, AQUA, GRAY = "#338ced", "#e76624", "#00a888", "#8a8a8a"
METHOD_COLORS = {"Risk modeli (LR)": BLUE, "Sezgisel kural": ORANGE, "Rastgele": GRAY}

BANDS = {"low": "düşük", "medium": "orta", "high": "yüksek"}
BAND_BADGES: dict[str, tuple[str, Literal["green", "orange", "red"]]] = {
    "low": (":material/check_circle:", "green"),
    "medium": (":material/warning:", "orange"),
    "high": (":material/error:", "red"),
}
STATUSES = {
    "ok": "LLM inceledi",
    "skipped-low-risk": "Düşük risk, LLM'e gitmedi",
    "skipped-no-llm": "LLM kapalı, kurallar çalıştı",
    "llm-error": "LLM çalışmadı",
    "error": "Aegis hatası",
}
VARIANTS = {
    "none": "Hafızasız",
    "placebo": "Alakasız kartlar",
    "structural": "Yapısal getirme",
    "vector": "Vektör getirme",
    "hybrid": "Hibrit getirme",
}


@st.cache_data
def _runs() -> list[dict[str, object]]:
    return data.load_runs([ROOT / data.DATASETS / "d4.jsonl", ROOT / data.RUNS])


@st.cache_data
def _curve(repos: tuple[str, ...]) -> tuple[dict[str, list[float]], int]:
    samples = data.triage_samples(ROOT / data.DATASETS)
    extra = data.llm_triage_scores(ROOT / data.RESULTS)
    curve = data.cost_recall(samples, SHARES, extra, repos)
    return curve, sum(s.repo in repos for s in samples)


@st.cache_data
def _triage_repos() -> list[str]:
    return sorted({s.repo for s in data.triage_samples(ROOT / data.DATASETS)})


@st.cache_resource
def _cards() -> list[data.CardEntry]:
    return data.load_cards(ROOT / data.DATASETS, ROOT / ".aegis/data")


@st.cache_data
def _rq2() -> dict[str, list[VariantScore]]:
    return data.rq2_scores(ROOT / data.DATASETS, ROOT / data.RESULTS)


@st.cache_data
def _recent(repo: Path) -> list[live.Commit]:
    return live.recent_commits(repo)


def _bars(rows: list[dict[str, object]], height: int = 190) -> Any:
    """Tek renkli yatay çubuklar; değer çubuğun ucunda yazar."""
    order = [str(r["ad"]) for r in rows]
    base = alt.Chart(pl.DataFrame(rows)).encode(
        y=alt.Y("ad:N", sort=order, title=None, axis=alt.Axis(labelLimit=220)),
        x=alt.X("sayi:Q", title=None, axis=None),
        tooltip=[alt.Tooltip("ad:N", title="Ad"), alt.Tooltip("sayi:Q", title="Çalıştırma")],
    )
    bars = base.mark_bar(color=BLUE, size=18, cornerRadiusEnd=4)
    labels = base.mark_text(align="left", dx=6, color=GRAY, fontSize=13).encode(text="sayi:Q")
    return (bars + labels).properties(height=height)


def home() -> None:
    st.title("Aegis")
    st.markdown(
        "Risk odaklı ve hafızalı PR inceleme sistemi. Her şey yerelde çalışır; kod dışarı çıkmaz "
        "ve PR asla bloklanmaz."
    )
    steps = [
        (
            ":material/filter_alt: 1. Riski ölç",
            "Klasik bir makine öğrenmesi modeli değişikliği puanlar. Düşük riskli PR'lar LLM'e "
            "hiç gitmez.",
        ),
        (
            ":material/history: 2. Geçmişi hatırla",
            "Aynı kodda daha önce düzeltilmiş hatalar bulunur ve incelemeye eklenir.",
        ),
        (
            ":material/rate_review: 3. İncele ve doğrula",
            "Yerel LLM değişikliği inceler. Diff'te karşılığı olmayan bulgular elenir, kalanlar "
            "PR'a yorum olarak yazılır.",
        ),
    ]
    for col, (title, text) in zip(st.columns(3), steps, strict=True):
        with col.container(border=True):
            st.markdown(f"**{title}**")
            st.write(text)

    st.subheader("Sayılarla")
    cols = st.columns(4)
    if repos := _triage_repos():
        curve, n = _curve(tuple(repos))
        value = curve["Risk modeli (LR)"][SHARES.index(DEFAULT_BUDGET / 100)]
        cols[0].metric(
            "Yakalanan hatalı PR",
            f"%{100 * value:.0f}",
            help=f"{n} gerçek PR'ın yalnızca %{DEFAULT_BUDGET}'ı LLM'e gönderildiğinde. "
            f"Rastgele seçim %{DEFAULT_BUDGET} yakalar.",
        )
        cols[0].caption(f"PR'ların %{DEFAULT_BUDGET}'ı LLM'e giderken")
    cols[1].metric("Hata kartı", f"{len(_cards()):,}".replace(",", "."))
    cols[1].caption("açık kaynak repoların geçmişinden")
    runs = _runs()
    cols[2].metric("Aegis çalıştırması", len(runs))
    cols[2].caption("gerçek PR'lar ve yerel kayıtlar")
    cols[3].metric("Denenen LLM", len(_rq2()))
    cols[3].caption("hafıza deneyinde, tamamı yerel")

    st.info(
        "Risk modeli işe yarıyor. Hafızanın ise denenen yerel modellerde LLM'in hata bulmasını "
        "artırdığı görülmedi; ayrıntılar **Deneyler** ekranında.",
        icon=":material/info:",
    )


def _show_review(result: ReviewResult) -> None:
    if result.risk is None:
        st.error(f"İnceleme yapılamadı: {result.error}")
        return
    band = str(result.risk.band)
    icon, color = BAND_BADGES[band]
    cols = st.columns([1, 3])
    with cols[0].container(border=True):
        st.metric("Risk skoru", f"{result.risk.score:.4f}")
        st.badge(f"{BANDS[band]} risk", icon=icon, color=color)
        low = result.risk.features.get("low_threshold")
        high = result.risk.features.get("high_threshold")
        if low is not None and high is not None:
            st.caption(f"Orta: {low:.4f} ve üstü · yüksek: {high:.4f} ve üstü")
    with cols[1].container(border=True):
        st.markdown("**Neden?**")
        st.markdown("\n".join(f"- {_plain(reason)}" for reason in result.risk.reasons))

    if result.status in {ReviewStatus.LLM_ERROR, ReviewStatus.ERROR}:
        st.warning(f"{STATUSES[result.status]}: {_plain(result.error or '')}")
    else:
        st.caption(
            f"{STATUSES[result.status]} · {result.files_reviewed} dosya · "
            f"{result.duration_seconds:.1f} sn"
        )
    if result.summary:
        st.markdown(f"**Özet:** {_plain(result.summary)}")

    st.subheader("Benzer geçmiş hatalar")
    if result.memory_error:
        st.warning(f"Hafıza okunamadı: {_plain(result.memory_error)}")
    elif band == "low":
        st.write("Risk düşük olduğu için hafızaya bakılmadı.")
    elif not result.memory_notes:
        st.write("İlgili hata kartı bulunamadı.")
    for note in result.memory_notes:
        with st.container(border=True):
            st.markdown(f"**{_plain(note.summary)}**")
            same = " · aynı dosya" if note.same_file else ""
            st.caption(f"{note.id} · {note.fix_date:%Y-%m-%d}{same}")
            if note.functions:
                st.markdown(", ".join(f"`{f}`" for f in note.functions))

    st.subheader(f"Bulgular ({len(result.findings)})")
    if not result.findings:
        st.write("Bulgu yok.")
    for f in result.findings:
        with st.container(border=True):
            st.markdown(f"**{_plain(f.title)}**")
            st.caption(f"{f.file}:{f.line} · {f.severity} · {f.category}")
            st.write(_plain(f.explanation))
            st.code(f.evidence, language="python")


def _plain(text: str) -> str:
    """Commit, kart ve LLM metinleri güvenilmezdir: Markdown (görsel, bağlantı) yorumlanmasın."""
    return re.sub(r"([\\`*_{}\[\]<>()#!|~$:])", r"\\\1", " ".join(text.split()))


def live_review() -> None:
    st.header("Canlı inceleme")
    st.caption(
        "Gerçek bir commit seçin; Aegis riskini ölçer ve aynı kodun geçmiş hatalarını getirir. "
        "Hiçbir dosyaya yazılmaz, GitHub'a yorum gönderilmez."
    )
    repos = live.list_repos(ROOT)
    if not repos:
        st.info(
            "Yerelde incelenebilecek repo yok. Önce `aegis mine <repo-url>` ve `aegis index` "
            "çalıştırın."
        )
        return
    left, right = st.columns([1, 3])
    repo = left.selectbox("Repo", repos, format_func=lambda p: p.name.replace("__", "/"))
    commit: live.Commit | None = right.selectbox(
        "Commit", _recent(repo), format_func=lambda c: f"{c.date} · {c.sha[:8]} · {c.subject}"
    )
    sha = st.text_input("Ya da commit SHA'sı", placeholder="en az 7 hane; boşsa listeden seçilen")
    if sha.strip():
        commit = live.find_commit(repo, sha)
        if commit is None:
            st.warning("Bu repoda böyle bir commit yok (merge commit'leri incelenmez).")
            return
    llm = st.toggle("Yerel LLM ile de incele", help="Ollama ve qwen2.5-coder:7b gerekir.")
    if commit is None:
        return
    wanted = (repo, commit.sha, llm)
    if st.button("İncele", type="primary", icon=":material/play_arrow:"):
        try:
            with st.spinner("İnceleniyor…"):
                st.session_state["review"] = (
                    wanted,
                    live.review_commit(ROOT, repo, commit.sha, llm=llm),
                )
        except subprocess.CalledProcessError:
            st.error("Commit okunamadı (reponun ilk commit'i olabilir).")
            return
    # Seçim değişince eski sonuç başka bir commit'inmiş gibi görünmesin.
    done = st.session_state.get("review")
    if done and done[0] == wanted:
        st.divider()
        st.markdown(f"**{_plain(commit.subject)}** · `{commit.sha[:8]}` · {commit.date}")
        _show_review(done[1])
        st.caption(
            f"Bant eşikleri %{100 * live.LLM_BUDGET:.0f} LLM bütçesine göredir. Model eski "
            "commit'leri eğitimde görmüş olabilir; bu ekran gösterim içindir, ölçüm değildir."
        )


def overview() -> None:
    st.header("PR geçmişi")
    st.caption(
        "Gerçek PR'larda Aegis çalıştırmaları: D4 veri seti ve varsa yerel `.aegis/runs.jsonl`."
    )
    runs = _runs()
    if not runs:
        st.info("Çalıştırma kaydı bulunamadı.")
        return
    totals = data.run_totals(runs)
    cols = st.columns(5)
    cols[0].metric("Çalıştırma", totals["runs"])
    cols[1].metric("PR", totals["prs"])
    cols[2].metric("LLM'e yönlendirilen", f"%{100 * totals['llm_share']:.0f}")
    cols[3].metric("Bulgu", totals["findings"])
    cols[4].metric("Ortalama süre", f"{totals['mean_seconds']:.1f} sn")

    left, right = st.columns(2)
    left.subheader("Risk bantları")
    left.altair_chart(
        _bars([{"ad": BANDS[b], "sayi": totals["bands"].get(b, 0)} for b in BANDS], height=130)
    )
    right.subheader("Sonuçlar")
    right.altair_chart(
        _bars(
            [
                {"ad": STATUSES.get(s, s), "sayi": count}
                for s, count in sorted(totals["statuses"].items(), key=lambda kv: -kv[1])
            ],
            height=130,
        )
    )

    st.subheader("Çalıştırmalar")
    table = pl.DataFrame(
        [
            {
                "tarih": str(r.get("started_at", ""))[:16].replace("T", " "),
                "repo": r.get("repo"),
                "PR": r.get("pr"),
                "risk": r.get("risk_score"),
                "bant": BANDS.get(str(r.get("risk_band")), "-"),
                "durum": STATUSES.get(str(r.get("status")), str(r.get("status"))),
                "bulgu": r.get("findings"),
                "satır": r.get("changed_lines"),
                "süre (sn)": r.get("duration_seconds"),
            }
            for r in runs
        ]
    )
    st.dataframe(table, hide_index=True)


def gatekeeper() -> None:
    st.header("Gatekeeper")
    st.caption(
        "RQ1 örneklemi: 25 zaman penceresinden 1.250 gerçek PR. LLM bütçesi, PR'ların ne kadarının "
        "LLM'e gönderileceğidir; eğri her bütçede yakalanan hatalı PR oranını gösterir "
        "(pencere ortalaması)."
    )
    repos = _triage_repos()
    if not repos:
        st.info("`eval/datasets/rq1-triage.jsonl` bulunamadı.")
        return
    chosen = st.multiselect("Repolar", repos, default=repos)
    if not chosen:
        st.warning("En az bir repo seçin.")
        return
    curve, n = _curve(tuple(chosen))
    budget = st.slider("LLM bütçesi (PR'ların yüzdesi)", 5, 100, DEFAULT_BUDGET, step=5)
    i = SHARES.index(budget / 100)

    cols = st.columns(len(curve))
    for col, (name, values) in zip(cols, curve.items(), strict=True):
        col.metric(name, f"%{100 * values[i]:.1f}", help="Yakalanan hatalı PR oranı")
    st.caption(f"{n} PR. Rastgele seçim aynı bütçede %{budget} yakalar.")

    rows = [
        {"pay": round(100 * share), "yontem": name, "recall": round(100 * values[j], 1)}
        for name, values in [*curve.items(), ("Rastgele", SHARES)]
        for j, share in enumerate(SHARES)
    ]
    names = [*curve, "Rastgele"]
    # Vega alan adlarında parantez ve kesme işareti sorun çıkarır; başlıklar ayrıca verilir.
    axis = alt.Scale(domain=[0, 100])
    lines = (
        alt.Chart(pl.DataFrame(rows))
        .mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=64, opacity=0))
        .encode(
            x=alt.X("pay:Q", title="LLM'e gönderilen PR'lar (%)", scale=axis),
            y=alt.Y("recall:Q", title="Yakalanan hatalı PR'lar (%)", scale=axis),
            color=alt.Color(
                "yontem:N",
                title=None,
                scale=alt.Scale(domain=names, range=[METHOD_COLORS.get(n, AQUA) for n in names]),
                legend=alt.Legend(orient="top", labelLimit=260),
            ),
            tooltip=[
                alt.Tooltip("yontem:N", title="Yöntem"),
                alt.Tooltip("pay:Q", title="LLM'e giden (%)"),
                alt.Tooltip("recall:Q", title="Yakalanan (%)"),
            ],
        )
    )
    rule = alt.Chart(pl.DataFrame({"pay": [budget]})).mark_rule(color=GRAY).encode(x="pay:Q")
    st.altair_chart((lines + rule).properties(height=420))


def memory() -> None:
    st.header("Hafıza")
    entries = _cards()
    st.caption(
        f"{len(entries)} hata kartı (D2 kartları ve varsa yerel durum arşivi). Dosya, fonksiyon, "
        "özet, issue numarası ya da kart kimliğiyle arayın."
    )
    if not entries:
        st.info("Hata kartı bulunamadı.")
        return
    left, right = st.columns([3, 1])
    query = left.text_input("Ara", placeholder="ör. pool.py, ConnectionPool, #89")
    repos = sorted({e.repo for e in entries})
    repo = right.selectbox("Repo", ["tümü", *repos])
    hits = data.search_cards(entries, query, None if repo == "tümü" else repo)
    shown = hits[:50]
    more = f"; ilk {len(shown)} gösteriliyor" if len(hits) > len(shown) else ""
    st.write(f"{len(hits)} sonuç{more}.")
    for e in shown:
        c = e.card
        issue = f" · #{c.issue.number}" if c.issue else ""
        with st.expander(f"{c.id} · {e.repo}{issue} · {c.fix_date:%Y-%m-%d} · {c.summary[:80]}"):
            st.markdown(f"**Düzeltme commit'i:** `{c.fix_sha[:12]}`")
            if c.files:
                st.markdown("**Dosyalar:** " + ", ".join(f"`{f}`" for f in c.files))
            if c.functions:
                st.markdown("**Fonksiyonlar:** " + ", ".join(f"`{f}`" for f in c.functions))
            if c.before or c.after:
                a, b = st.columns(2)
                a.markdown("**Önce**")
                a.code(c.before or "(boş)", language="python")
                b.markdown("**Sonra**")
                b.code(c.after or "(boş)", language="python")
            elif c.fix_diff:
                st.code(c.fix_diff, language="diff")


def _memory_experiment(scores: dict[str, list[VariantScore]]) -> None:
    st.subheader("Hafıza, LLM'in hata bulmasına yardım ediyor mu?")
    st.write(
        "Aynı commit'ler dört şekilde incelendi: hafızasız, alakasız kartlarla ve iki getirme "
        "yöntemiyle. Geçmiş hata kartları tespiti artırmadı; alakasız kartlarla aradaki fark "
        "iki modelde de anlamlı değil."
    )
    model = st.segmented_control("Model", list(scores), default=list(scores)[0])
    if model is None:
        return
    rows = [
        {"varyant": VARIANTS[v.variant], "olcu": name, "oran": 100 * hit / max(total, 1),
         "sayi": f"{hit}/{total}"}
        for v in scores[model]
        for name, hit, total in (
            ("Tespit (hatalı commit'lerde)", v.detected, v.buggy),
            ("Yanlış alarm (temiz commit'lerde)", v.false_alarms, v.clean),
        )
    ]  # fmt: skip
    order = [VARIANTS[v.variant] for v in scores[model]]
    frame = pl.DataFrame(rows)
    for col, name, color in zip(
        st.columns(2), dict.fromkeys(str(r["olcu"]) for r in rows), (BLUE, ORANGE), strict=True
    ):
        base = alt.Chart(frame.filter(pl.col("olcu") == name)).encode(
            y=alt.Y("varyant:N", sort=order, title=None, axis=alt.Axis(labelLimit=200)),
            x=alt.X("oran:Q", title="%", scale=alt.Scale(domain=[0, 60])),
            tooltip=[
                alt.Tooltip("varyant:N", title="Varyant"),
                alt.Tooltip("oran:Q", title="Oran (%)", format=".1f"),
                alt.Tooltip("sayi:N", title="Commit"),
            ],
        )
        bars = base.mark_bar(color=color, size=18, cornerRadiusEnd=4)
        labels = base.mark_text(align="left", dx=6, color=GRAY, fontSize=13).encode(
            text=alt.Text("oran:Q", format=".0f")
        )
        col.markdown(f"**{name}**")
        col.altair_chart((bars + labels).properties(height=200))


def experiments() -> None:
    st.header("Deneyler")
    if scores := _rq2():
        _memory_experiment(scores)
    st.subheader("Raporlar")
    summaries = data.result_summaries(ROOT / data.RESULTS, ROOT / "docs")
    if not summaries:
        st.info("Henüz deney özeti yok.")
        return
    title = st.selectbox("Özet", list(summaries))
    text = summaries[title].read_text(encoding="utf-8")
    # Göreli görsel yolları tarayıcıda çözülmez; yalnızca metin ve tablolar gösterilir.
    st.markdown("\n".join(line for line in text.splitlines() if not line.startswith("![")))


PAGES = {
    "Ana sayfa": home,
    "Canlı inceleme": live_review,
    "PR geçmişi": overview,
    "Gatekeeper": gatekeeper,
    "Hafıza": memory,
    "Deneyler": experiments,
}


def main() -> None:
    st.set_page_config(page_title="Aegis", page_icon=":material/shield:", layout="wide")
    st.sidebar.title(":material/shield: Aegis")
    page = st.sidebar.radio("Ekran", list(PAGES), label_visibility="collapsed")
    # Yalnızca klasör adı: tam yol kullanıcı adını içerir ve demoda ekranda görünür.
    st.sidebar.caption(f"Kaynak: `{ROOT.resolve().name}`")
    PAGES[page]()


main()
