from agent.react import parse_action, tool_read_repo_file


def test_parse_action_takes_last_json_block():
    text = """Thought: let me look.
```json
{"tool": "read_repo_file", "args": {"path": "a.py"}}
```
Actually, better:
```json
{"tool": "finish", "args": {"diagnosis": "d", "fix": "f"}}
```"""
    action = parse_action(text)
    assert action == {"tool": "finish", "args": {"diagnosis": "d", "fix": "f"}}


def test_parse_action_coerces_bare_string_args():
    # seen in the wild: models emit args as a plain string instead of an object
    action = parse_action('```json\n{"tool": "read_repo_file", "args": "a.py"}\n```')
    assert action == {"tool": "read_repo_file", "args": {"path": "a.py"}}


def test_parse_action_accepts_flat_form():
    # DeepSeek-V3 emits parameters at the top level instead of under "args"
    text = '```json\n{"tool": "finish", "diagnosis": "race", "fix": "use one UPDATE"}\n```'
    assert parse_action(text)["args"] == {"diagnosis": "race", "fix": "use one UPDATE"}


def test_parse_action_survives_unfenced_and_embedded_braces():
    # no code fence, and the fix string itself contains braces and quotes
    text = (
        "Thought: done.\n"
        '{"tool": "finish", "args": {"diagnosis": "d", "fix": "if x: {\\"a\\": 1}"}}'
    )
    action = parse_action(text)
    assert action["tool"] == "finish"
    assert action["args"]["fix"] == 'if x: {"a": 1}'


def test_parse_action_rejects_garbage():
    assert parse_action("no action here") is None
    assert parse_action('```json\n{"not_a_tool": 1}\n```') is None
    assert parse_action("```json\n{broken\n```") is None


def test_read_repo_file_confined_to_root():
    assert "escapes" in tool_read_repo_file("../../etc/passwd")
    assert "no such file" in tool_read_repo_file("does_not_exist_xyz.py")
    content = tool_read_repo_file("pyproject.toml")
    assert "devmemory" in content
