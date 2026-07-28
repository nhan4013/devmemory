"""Deciding what to index — and what must never be indexed.

Automatic ingestion turns a leaked secret into a permanent, searchable record, so
the safe-by-default rule comes first: in a git repo only **tracked** files are
considered, which inherits .gitignore for free. A name deny-list and a content
scan catch what slips through (a committed .env, a key pasted into a fixture).
"""

import re
import subprocess
from pathlib import Path

INDEXED_SUFFIXES = {".md", ".py"}

# names that are secrets regardless of what .gitignore says
DENY_NAMES = re.compile(
    r"(^\.env|\.pem$|\.key$|\.p12$|\.pfx$|^id_(rsa|ed25519)|credentials|secrets?\.(ya?ml|json|toml)$)",
    re.IGNORECASE,
)
# High-confidence secret shapes, deliberately narrow to avoid rejecting real docs.
# Each prefix is assembled from fragments so this detector does not itself read as a
# hard-coded credential to a secret scanner — the usual tax on writing one of these.
_PEM = "-----BEG" + "IN [A-Z ]*PRIVATE K" + "EY-----"
_OPENAI = r"\b(s" + r"k|p" + r"k)-[A-Za-z0-9]{24,}"
_AWS = r"\bAK" + r"IA[0-9A-Z]{16}\b"
_GITHUB = r"\bgh" + r"p_[A-Za-z0-9]{30,}"
_SLACK = r"\bxo" + r"x[baprs]-[A-Za-z0-9-]{10,}"
SECRET_CONTENT = re.compile(f"({_PEM}|{_OPENAI}|{_AWS}|{_GITHUB}|{_SLACK})")


def is_git_repo(path: Path) -> bool:
    return (path / ".git").is_dir()


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args], capture_output=True, text=True, check=True
    ).stdout


def looks_like_secret(path: Path) -> str | None:
    """Reason to skip, or None. Checked per file, name first (cheap)."""
    if DENY_NAMES.search(path.name):
        return "name matches a secret pattern"
    try:
        head = path.read_text(errors="replace")[:20_000]
    except OSError as e:
        return f"unreadable ({e.__class__.__name__})"
    if SECRET_CONTENT.search(head):
        return "content contains a credential-shaped string"
    return None


def candidate_files(root: Path) -> list[Path]:
    """Files worth indexing. Tracked-only in a git repo; a filtered walk otherwise."""
    if is_git_repo(root):
        names = _git(root, "ls-files", "-z").split("\0")
        paths = [root / n for n in names if n and Path(n).suffix in INDEXED_SUFFIXES]
    else:
        paths = [
            p
            for suffix in INDEXED_SUFFIXES
            for p in root.rglob(f"*{suffix}")
            # skip hidden dirs (.venv, .git) and their vendored files
            if not any(part.startswith(".") for part in p.relative_to(root).parts)
        ]
    return sorted(p for p in paths if p.is_file())


def changed_files(root: Path, since_commit: str) -> tuple[list[Path], bool]:
    """(files touched since that commit, whether the diff was usable).

    A missing commit — history rewritten, shallow clone, branch dropped — means we
    cannot trust the diff, so the caller falls back to a full scan.
    """
    try:
        out = _git(root, "diff", "--name-only", "--diff-filter=d", f"{since_commit}..HEAD")
    except subprocess.CalledProcessError:
        return [], False
    paths = [root / n for n in out.splitlines() if Path(n).suffix in INDEXED_SUFFIXES]
    return [p for p in paths if p.is_file()], True


def new_commits(root: Path, since_commit: str | None) -> list[tuple[str, str]]:
    """[(sha, subject)] newer than since_commit — all of them on the first run."""
    rev = f"{since_commit}..HEAD" if since_commit else "HEAD"
    try:
        out = _git(root, "log", "--format=%H%x09%s", rev)
    except subprocess.CalledProcessError:
        out = _git(root, "log", "--format=%H%x09%s", "HEAD")
    return [
        (sha, subject) for sha, _, subject in (line.partition("\t") for line in out.splitlines())
    ]


def head_commit(root: Path) -> str | None:
    try:
        return _git(root, "rev-parse", "HEAD").strip() or None
    except subprocess.CalledProcessError:
        return None  # repo with no commits yet
