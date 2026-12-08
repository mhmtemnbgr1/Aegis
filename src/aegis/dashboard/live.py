"""Canlı inceleme: yereldeki bir klonun tek commit'ini gerçek Aegis hattından geçirir.

`aegis review` ile aynı adımlar (gatekeeper → hafıza → isteğe bağlı yerel LLM → doğrulama). Farkı:
hiçbir şey yazmaz; LLM cache'i ve `runs.jsonl` kullanılmaz.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from aegis.config import AegisConfig, AgentConfig, GatekeeperConfig
from aegis.diff import git_commit_messages, git_diff
from aegis.gatekeeper.factory import make_gatekeeper, make_memory
from aegis.mining.gitfiles import git
from aegis.review import ANALYST, ReviewResult, run_review

LLM_BUDGET = 0.4
"""Bant eşikleri bu bütçeye göre modelin doğrulama skorlarından gelir (RQ1'deki %40)."""

_SHA = re.compile(r"[0-9a-f]{7,40}")


@dataclass(frozen=True)
class Commit:
    sha: str
    date: str
    subject: str


def list_repos(root: Path) -> list[Path]:
    """Klonu, madencilik geçmişi ve hata kartları yerelde olan repolar."""
    config = AegisConfig()
    data = root / config.mining.data_dir
    clones = root / config.mining.clone_dir
    if not clones.is_dir():
        return []
    return [
        p
        for p in sorted(clones.iterdir())
        if (p / ".git").exists()
        and (data / p.name / "commits.parquet").is_file()
        and (data / p.name / "cards.jsonl").is_file()
    ]


def _commits(repo: Path, *args: str) -> list[Commit]:
    log = git(repo, "log", "--no-merges", "--format=%H%x1f%cs%x1f%s", *args)
    return [Commit(*line.split("\x1f", 2)) for line in log.splitlines() if line]


def recent_commits(repo: Path, limit: int = 100) -> list[Commit]:
    """Python dosyasına dokunan son commit'ler, en yeni üstte."""
    return _commits(repo, f"-{limit}", "HEAD", "--", "*.py")


def find_commit(repo: Path, sha: str) -> Commit | None:
    """SHA (en az 7 hane) ile commit; yoksa, merge ya da geçersizse `None`."""
    sha = sha.strip().lower()
    if not _SHA.fullmatch(sha):
        return None
    try:
        found = _commits(repo, "--no-walk", sha, "--")
    except Exception:  # bilinmeyen ya da belirsiz SHA
        return None
    return found[0] if found else None


def review_commit(root: Path, repo: Path, sha: str, *, llm: bool = False) -> ReviewResult:
    """Commit'i ebeveynine göre inceler. Hafıza yalnızca commit tarihinden önceki fix'leri görür."""
    config = AegisConfig(
        gatekeeper=GatekeeperConfig(mode="model", max_llm_pr_ratio=LLM_BUDGET),
        # RQ2 ile aynı bağlam penceresi; varsayılanda Ollama uzun istemleri sessizce keser.
        agents={ANALYST: AgentConfig(num_ctx=16_384, timeout_seconds=300)},
    )
    base, data = f"{sha}~1", root / config.mining.data_dir
    gatekeeper, warning = make_gatekeeper(
        config, repo, base, sha, data_root=data, models_dir=root / config.gatekeeper.models_dir
    )
    memory, _ = make_memory(
        config, repo, base, sha, data_root=data, index_root=root / config.memory.index_path
    )
    result = run_review(
        git_diff(base, sha, repo=repo),
        config,
        metadata=git_commit_messages(base, sha, repo=repo),
        llm_enabled=llm,
        gatekeeper=gatekeeper,
        memory=memory,
    )
    if warning and result.risk is not None:
        result.risk.reasons.append(warning)
    return result
