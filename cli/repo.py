"""`devmem init` and `devmem sync` — turning a repo into something DevMemory keeps
up with on its own.

The design point: a commit is the trigger, not a filesystem watcher. Every Ctrl-S
would mean re-embedding half-written code — expensive and noisy. A commit is the
developer saying "this state means something", so a post-commit hook is both
cheaper and a better signal.
"""

import asyncio
import hashlib
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text

from app.db import SessionLocal
from app.models import Document, Job
from worker.discover import (
    candidate_files,
    changed_files,
    head_commit,
    is_git_repo,
    looks_like_secret,
    new_commits,
)

HOOK_MARKER = "# devmemory sync hook"


def devmem_bin() -> str:
    """Absolute path to the devmem that is installing the hook.

    A git hook does not inherit the shell's PATH assumptions, and the documented
    install puts devmem inside a virtualenv — so a bare `devmem` in the hook is a
    silent no-op. Embedding the path is what makes the hook actually fire.
    """
    candidate = Path(sys.executable).parent / "devmem"
    return str(candidate) if candidate.exists() else "devmem"


def hook_body(binary: str) -> str:
    # Resolve the repo from git itself, not the shell's cwd: a hook can run from a
    # subdirectory, and a shared hooks dir runs this same script for every repo.
    return f"""{HOOK_MARKER}
# Index the new commit in the background; never block or fail the commit.
_devmem_root=$(git rev-parse --show-toplevel 2>/dev/null) || _devmem_root=""
_devmem_bin="{binary}"
command -v "$_devmem_bin" >/dev/null 2>&1 || _devmem_bin=$(command -v devmem 2>/dev/null)
if [ -n "$_devmem_root" ] && [ -n "$_devmem_bin" ]; then
  ( "$_devmem_bin" sync "$_devmem_root" --quiet >/dev/null 2>&1 & ) || true
fi
"""


async def _source_id(session, type_: str, uri: str) -> int:
    row = (
        await session.execute(text("SELECT id FROM sources WHERE uri = :uri"), {"uri": uri})
    ).first()
    if row:
        return row.id
    return (
        (
            await session.execute(
                text("INSERT INTO sources (type, uri) VALUES (:t, :uri) RETURNING id"),
                {"t": type_, "uri": uri},
            )
        )
        .one()
        .id
    )


async def _queue(session, source_id: int, title: str, raw_uri: str, file_hash: str) -> bool:
    """Insert document + job in this transaction. False when already indexed."""
    dup = (
        await session.execute(
            text("SELECT 1 FROM documents WHERE file_hash = :h"), {"h": file_hash}
        )
    ).first()
    if dup:
        return False
    old = (
        await session.execute(text("SELECT id FROM documents WHERE raw_uri = :u"), {"u": raw_uri})
    ).first()
    if old:  # same path, new content -> replace the stale version
        await session.execute(text("DELETE FROM jobs WHERE doc_id = :id"), {"id": old.id})
        await session.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": old.id})
        await session.execute(text("DELETE FROM documents WHERE id = :id"), {"id": old.id})
    doc = Document(source_id=source_id, title=title, raw_uri=raw_uri, file_hash=file_hash)
    session.add(doc)
    await session.flush()
    session.add(Job(doc_id=doc.id))
    return True


def hooks_dir(root: Path) -> Path:
    """Where git will actually look for hooks — honours core.hooksPath, which
    silently overrides .git/hooks (writing there instead would do nothing)."""
    out = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--git-path", "hooks"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    hooks = Path(out)
    return hooks if hooks.is_absolute() else root / hooks


def install_hook(root: Path, *, allow_shared: bool = False) -> str:
    """Install the post-commit hook, never clobbering an unrelated one.

    If git is configured with a hooks directory outside this repo (a global
    core.hooksPath), installing there would silently affect every repository on the
    machine. That is a decision for the developer, not for us, so it needs
    --allow-shared-hooks.
    """
    hooks = hooks_dir(root)
    try:
        shared = not hooks.resolve().is_relative_to(root.resolve())
    except OSError:
        shared = True
    if shared and not allow_shared:
        return (
            f"skipped: git hooks live outside this repo ({hooks}), so installing there\n"
            f"    would affect every repository on this machine.\n"
            f"    Re-run with --allow-shared-hooks to accept that, or scope hooks to this\n"
            f"    repo first:  git -C {root} config core.hooksPath .git/hooks"
        )

    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "post-commit"
    scope = "shared hooks dir" if shared else "repo"
    body = hook_body(devmem_bin())

    if hook.exists():
        existing = hook.read_text()
        if HOOK_MARKER in existing:
            return f"hook already installed ({hook})"
        hook.write_text(existing.rstrip("\n") + "\n\n" + body)
        hook.chmod(0o755)
        return f"appended to existing hook in {scope}: {hook}"
    hook.write_text(f"#!/bin/sh\n{body}")
    hook.chmod(0o755)
    return f"installed hook in {scope}: {hook}"


async def sync(root: Path, *, full: bool = False, quiet: bool = False) -> dict:
    """Index whatever changed. Returns counts; safe to run repeatedly."""
    root = root.resolve()
    uri = str(root)
    stats = {"files": 0, "commits": 0, "skipped_secrets": 0, "mode": "full"}

    async with SessionLocal() as session:
        source_id = await _source_id(session, "repo" if is_git_repo(root) else "note", uri)
        last = (
            await session.execute(
                text("SELECT last_synced_commit FROM sources WHERE id = :id"), {"id": source_id}
            )
        ).scalar_one()

        files: list[Path] = []
        if is_git_repo(root) and last and not full:
            files, ok = changed_files(root, last)
            stats["mode"] = "incremental" if ok else "full (history diverged)"
            if not ok:
                files = candidate_files(root)
        else:
            files = candidate_files(root)

        for f in files:
            reason = looks_like_secret(f)
            if reason:
                stats["skipped_secrets"] += 1
                if not quiet:
                    print(f"  skip {f.relative_to(root)} — {reason}")
                continue
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            if await _queue(session, source_id, f.name, str(f), digest):
                stats["files"] += 1

        if is_git_repo(root):
            for sha, subject in new_commits(root, None if full else last):
                if await _queue(session, source_id, subject, f"git:{root}#{sha}", f"commit:{sha}"):
                    stats["commits"] += 1

            head = head_commit(root)
            if head:
                await session.execute(
                    text("UPDATE sources SET last_synced_commit = :c WHERE id = :id"),
                    {"c": head, "id": source_id},
                )

        await session.commit()
    return stats


async def init(root: Path, *, allow_shared_hooks: bool = False) -> None:
    root = root.resolve()
    print(f"DevMemory init — {root}")

    async with SessionLocal() as session:  # fail fast with a useful message
        try:
            await session.execute(text("SELECT 1"))
        except Exception as e:
            print(f"\n  cannot reach PostgreSQL: {type(e).__name__}")
            print("  start the services first:  docker compose up -d")
            print("  then apply migrations:     alembic upgrade head")
            return

    stats = await sync(root, full=True)
    print(
        f"  indexed {stats['files']} file(s), {stats['commits']} commit(s)"
        + (
            f", skipped {stats['skipped_secrets']} secret-like file(s)"
            if stats["skipped_secrets"]
            else ""
        )
    )

    if is_git_repo(root):
        result = install_hook(root, allow_shared=allow_shared_hooks)
        print(f"  {result}")
        if result.startswith("skipped"):
            print("\nIndexed, but commits will NOT sync automatically until a hook is installed.")
        else:
            print("\nDone. Every commit from now on is indexed automatically.")
    else:
        print("\nDone. Not a git repo, so no hook installed — re-run `devmem sync` after changes.")
    print("Process the queue with:  python -m worker.main --drain")


def sync_cmd(root: Path, *, full: bool, quiet: bool) -> None:
    stats = asyncio.run(sync(root, full=full, quiet=quiet))
    if not quiet:
        print(
            f"{stats['mode']}: {stats['files']} file(s), {stats['commits']} commit(s) queued"
            + (
                f", {stats['skipped_secrets']} skipped as secret-like"
                if stats["skipped_secrets"]
                else ""
            )
        )
