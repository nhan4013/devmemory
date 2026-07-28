"""AST-based Python chunking via tree-sitter: one chunk per top-level function/class
(kept whole, prefixed with the module's imports as scope header), plus one chunk for
remaining module-level code."""

from functools import lru_cache

from worker.parsers import MAX_CHUNK_CHARS, _estimate_tokens

DEF_NODES = {"function_definition", "class_definition", "decorated_definition"}
IMPORT_NODES = {"import_statement", "import_from_statement"}


@lru_cache(maxsize=1)
def _parser():
    import tree_sitter
    import tree_sitter_python

    return tree_sitter.Parser(tree_sitter.Language(tree_sitter_python.language()))


def _def_name(node) -> str | None:
    if node.type == "decorated_definition":
        node = node.child_by_field_name("definition") or node
    name = node.child_by_field_name("name")
    return name.text.decode() if name else None


def parse_python(source: str, path: str = "") -> list[dict]:
    src = source.encode()
    root = _parser().parse(src).root_node

    imports = [
        src[n.start_byte : n.end_byte].decode() for n in root.children if n.type in IMPORT_NODES
    ]
    header = "\n".join(imports)

    chunks = []
    module_rest: list[str] = []
    for node in root.children:
        text = src[node.start_byte : node.end_byte].decode()
        if node.type in DEF_NODES:
            content = (f"# {path}\n{header}\n\n{text}" if header else f"# {path}\n{text}")[
                :MAX_CHUNK_CHARS
            ]
            chunks.append(
                {
                    "content": content,
                    "chunk_type": "code",
                    "token_count": _estimate_tokens(content),
                    "meta": {"name": _def_name(node), "kind": node.type, "path": path},
                }
            )
        elif node.type not in IMPORT_NODES and node.type != "comment":
            module_rest.append(text)

    module_text = "\n".join(imports + module_rest).strip()
    if module_text:
        content = f"# {path}\n{module_text}"[:MAX_CHUNK_CHARS]
        chunks.append(
            {
                "content": content,
                "chunk_type": "code",
                "token_count": _estimate_tokens(content),
                "meta": {"name": None, "kind": "module", "path": path},
            }
        )
    return chunks
