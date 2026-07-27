from worker.parsers import parse_commit, parse_markdown

MD = """# Title

intro text

## Setup

```md
# this heading lives inside a fence and must NOT split
## neither does this
```

after fence

## Usage

run it
"""


def test_markdown_splits_on_headings_not_inside_fences():
    chunks = parse_markdown(MD)
    headings = [c["meta"]["heading"] for c in chunks]
    assert headings == ["Title", "Setup", "Usage"]
    # the fenced pseudo-headings stayed inside the Setup chunk
    setup = chunks[1]["content"]
    assert "must NOT split" in setup and "after fence" in setup
    assert all(c["chunk_type"] == "md" for c in chunks)


COMMIT = """fix: handle empty query

diff --git a/app/main.py b/app/main.py
index 111..222 100644
--- a/app/main.py
+++ b/app/main.py
@@ -1 +1,2 @@
+guard
diff --git a/cli/main.py b/cli/main.py
index 333..444 100644
--- a/cli/main.py
+++ b/cli/main.py
@@ -5 +5,2 @@
+other
"""


def test_commit_message_plus_one_chunk_per_file_diff():
    chunks = parse_commit(COMMIT)
    assert len(chunks) == 3
    assert chunks[0]["content"] == "fix: handle empty query"
    assert [c["meta"].get("file") for c in chunks[1:]] == ["app/main.py", "cli/main.py"]
    assert all(c["chunk_type"] == "diff" for c in chunks[1:])
