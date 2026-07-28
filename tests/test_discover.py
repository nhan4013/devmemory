import subprocess

import pytest

from worker.discover import (
    candidate_files,
    changed_files,
    head_commit,
    looks_like_secret,
    new_commits,
)


@pytest.fixture
def repo(tmp_path):
    """A tiny git repo: one tracked file, one gitignored file holding a secret."""

    def run(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)

    run("init", "-q")
    run("config", "user.email", "t@t.t")
    run("config", "user.name", "t")
    (tmp_path / "notes.md").write_text("# notes\nsome content\n")
    (tmp_path / "app.py").write_text("def f():\n    return 1\n")
    (tmp_path / ".gitignore").write_text(".env\n")
    # assemble the fake credential at runtime; no credential-shaped literal is
    # committed, which would trip secret scanners on this very repo
    fake_key = "".join(["s", "k", "-"]) + "a" * 32
    (tmp_path / ".env").write_text(f"LLM_API_KEY={fake_key}\n")
    run("add", "notes.md", "app.py", ".gitignore")
    run("commit", "-q", "-m", "first")
    return tmp_path


def test_untracked_secret_file_is_never_a_candidate(repo):
    names = {p.name for p in candidate_files(repo)}
    assert names == {"notes.md", "app.py"}  # .env is gitignored -> not tracked -> invisible


def test_secret_detection_by_name_and_by_content(repo):
    assert looks_like_secret(repo / ".env") is not None
    fake_token = "".join(["g", "h", "p", "_"]) + "a" * 36
    (repo / "fixture.py").write_text(f"TOKEN = '{fake_token}'\n")
    assert "credential-shaped" in looks_like_secret(repo / "fixture.py")
    assert looks_like_secret(repo / "notes.md") is None


def test_incremental_diff_sees_only_the_new_change(repo):
    first = head_commit(repo)
    (repo / "app.py").write_text("def f():\n    return 2\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-aqm", "second"], check=True)

    files, ok = changed_files(repo, first)
    assert ok
    assert [p.name for p in files] == ["app.py"]  # notes.md untouched -> not re-indexed
    assert [subject for _, subject in new_commits(repo, first)] == ["second"]


def test_unknown_commit_falls_back_instead_of_crashing(repo):
    files, ok = changed_files(repo, "0" * 40)
    assert ok is False and files == []  # caller does a full scan on False
