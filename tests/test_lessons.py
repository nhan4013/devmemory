from agent.lessons import as_prompt_block


def test_prompt_block_is_empty_when_there_is_nothing_learned():
    # an empty block must not inject a dangling header into the prompt
    assert as_prompt_block([]) == ""


def test_prompt_block_lists_lessons_and_allows_dissent():
    block = as_prompt_block([{"id": "1", "text": "Lock TTL must outlast the job", "times_used": 0}])
    assert "- Lock TTL must outlast the job" in block
    # the model must be able to say a lesson does not apply, or lessons become dogma
    assert "not to apply" in block


def test_confirmation_fails_closed_without_a_terminal(monkeypatch, capsys):
    """The human gate must refuse when nobody is there to approve."""
    from cli.main import confirmed

    def no_stdin(_prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", no_stdin)
    assert confirmed("write this?") is False
    assert "không ghi gì" in capsys.readouterr().out


def test_confirmation_accepts_only_explicit_yes(monkeypatch):
    from cli.main import confirmed

    for answer, expected in [("y", True), ("yes", True), ("", False), ("n", False), ("Y", True)]:
        monkeypatch.setattr("builtins.input", lambda _p, a=answer: a)
        assert confirmed("?") is expected
