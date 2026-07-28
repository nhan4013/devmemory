"""Stack-trace normalization for similarity matching.

Strips what varies between occurrences of the SAME bug (memory addresses, line
numbers, absolute path prefixes, ids/numbers in the message) and keeps what
identifies it (exception type, call frames in order, function names).
Prior art: TraceSim, S3M, JetBrains dedup (arXiv:2205.00212).
"""

import re

FRAME_RE = re.compile(r'^\s*File "(?P<path>[^"]+)", line \d+, in (?P<func>\S+)')
EXC_RE = re.compile(
    r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt))(?::\s*(?P<msg>.*))?$"
)
HEX_RE = re.compile(r"0x[0-9a-fA-F]+")
NUM_RE = re.compile(r"\b\d+\b")
# keep the tail of the path: last 3 segments is enough to identify the module
PATH_PREFIX_RE = re.compile(r"^.*/(?=(?:[^/]+/){2}[^/]+$)")


def normalize_path(path: str) -> str:
    path = re.sub(r".*/(?:site|dist)-packages/", "", path)
    return PATH_PREFIX_RE.sub("", path)


def normalize_trace(raw: str) -> dict:
    """Parse a Python traceback -> {normalized, exception_type, top_frame}."""
    frames: list[str] = []
    exc_type, exc_msg = "", ""

    for line in raw.splitlines():
        m = FRAME_RE.match(line)
        if m:
            frames.append(f"{normalize_path(m.group('path'))}:{m.group('func')}")
            continue
        m = EXC_RE.match(line.strip())
        if m:
            exc_type = m.group("type")
            msg = m.group("msg") or ""
            # scrub volatile parts of the message: addresses, ids, counts
            msg = HEX_RE.sub("0x?", msg)
            exc_msg = NUM_RE.sub("N", msg).strip()

    normalized = "\n".join([f"{exc_type}: {exc_msg}".strip(": ")] + [f"  at {f}" for f in frames])
    return {
        "normalized": normalized,
        "exception_type": exc_type or "Unknown",
        "top_frame": frames[-1] if frames else "",  # deepest frame = crash site
    }
