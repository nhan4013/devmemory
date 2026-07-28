from worker.code_chunker import parse_python

SRC = """import os
from pathlib import Path

CONSTANT = 42

def helper(x):
    return x + CONSTANT

@decorator
class Service:
    def method(self):
        return os.getcwd()
"""


def test_defs_become_chunks_with_import_header():
    chunks = parse_python(SRC, path="app/service.py")
    names = [(c["meta"]["kind"], c["meta"]["name"]) for c in chunks]
    assert ("function_definition", "helper") in names
    assert ("decorated_definition", "Service") in names
    assert ("module", None) in names

    helper = next(c for c in chunks if c["meta"]["name"] == "helper")
    # function kept whole, imports prepended as scope header, path stamped
    assert "def helper(x):" in helper["content"]
    assert "import os" in helper["content"]
    assert helper["content"].startswith("# app/service.py")
    assert helper["chunk_type"] == "code"

    module = next(c for c in chunks if c["meta"]["kind"] == "module")
    assert "CONSTANT = 42" in module["content"]
    assert "def helper" not in module["content"]
