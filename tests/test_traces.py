from ml.traces import normalize_trace

TRACE = """Traceback (most recent call last):
  File "/home/lucas/projects/devmemory/.venv/lib/python3.12/site-packages/sqlalchemy/engine/base.py", line 1967, in _exec_single_context
    self.dialect.do_execute(
  File "/home/lucas/projects/devmemory/worker/main.py", line 88, in _process_document
    session.add_all(rows)
ConnectionRefusedError: [Errno 111] Connection refused at 0x7f3a2b1c9d40 after 3 retries
"""


def test_normalize_strips_volatile_parts():
    n = normalize_trace(TRACE)
    assert n["exception_type"] == "ConnectionRefusedError"
    # line numbers, hex addresses, counts gone
    assert "1967" not in n["normalized"]
    assert "0x7f3a" not in n["normalized"]
    assert "3 retries" not in n["normalized"]
    assert "0x?" in n["normalized"] and "N retries" in n["normalized"]
    # site-packages prefix stripped, frame order kept, deepest frame = top_frame
    assert "at sqlalchemy/engine/base.py:_exec_single_context" in n["normalized"]
    assert n["top_frame"] == "devmemory/worker/main.py:_process_document"


def test_same_bug_different_run_normalizes_identically():
    other = (
        TRACE.replace("1967", "2041")
        .replace("0x7f3a2b1c9d40", "0xdeadbeef")
        .replace("3 retries", "7 retries")
    )
    assert normalize_trace(other)["normalized"] == normalize_trace(TRACE)["normalized"]
