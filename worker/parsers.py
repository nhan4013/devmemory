"""Chunkers for Phase 1: markdown (heading-aware) and git commits (message + per-file diff)."""

import re

FENCE_RE = re.compile(r"^(```|~~~)")
HEADING_RE = re.compile(r"^#{1,2}\s+(.*)")
DIFF_FILE_RE = re.compile(r"diff --git a/(\S+)")

# ponytail: hard char cap, blind split on overflow; smarter splitting when embedding lands (Phase 2)
MAX_CHUNK_CHARS = 8000


def _estimate_tokens(text: str) -> int:
    return len(text) // 4


def parse_markdown(text: str) -> list[dict]:
    """Split on H1/H2 headings, never inside a code fence. Fences stay whole."""
    sections: list[tuple[str, list[str]]] = []
    heading = ""
    buf: list[str] = []
    in_fence = False
    fence_marker = ""

    for line in text.splitlines():
        stripped = line.lstrip()
        if in_fence:
            buf.append(line)
            if stripped.startswith(fence_marker):
                in_fence = False
            continue
        fence = FENCE_RE.match(stripped)
        if fence:
            in_fence = True
            fence_marker = fence.group(1)
            buf.append(line)
            continue
        h = HEADING_RE.match(line)
        if h:
            if "".join(buf).strip():
                sections.append((heading, buf))
            heading = h.group(1).strip()
            buf = [line]
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((heading, buf))

    chunks = []
    for heading, sec_lines in sections:
        content = "\n".join(sec_lines).strip()
        for i in range(0, len(content), MAX_CHUNK_CHARS):
            part = content[i : i + MAX_CHUNK_CHARS]
            chunks.append(
                {
                    "content": part,
                    "chunk_type": "md",
                    "token_count": _estimate_tokens(part),
                    "meta": {"heading": heading},
                }
            )
    return chunks


def parse_commit(raw: str) -> list[dict]:
    """`git show --patch --format=%B` output: commit message, then diffs.

    One chunk for the message, one per file diff."""
    parts = raw.split("\ndiff --git ")
    chunks = []
    message = parts[0].strip()
    if message:
        chunks.append(
            {
                "content": message[:MAX_CHUNK_CHARS],
                "chunk_type": "md",
                "token_count": _estimate_tokens(message),
                "meta": {"section": "message"},
            }
        )
    for p in parts[1:]:
        diff_text = ("diff --git " + p)[:MAX_CHUNK_CHARS]
        m = DIFF_FILE_RE.match(diff_text)
        chunks.append(
            {
                "content": diff_text,
                "chunk_type": "diff",
                "token_count": _estimate_tokens(diff_text),
                "meta": {"file": m.group(1) if m else None},
            }
        )
    return chunks
