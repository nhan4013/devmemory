from app.pipeline import build_prompt


def test_prompt_numbers_sources_and_ends_with_question():
    sources = [
        {"chunk_type": "md", "title": "notes.md", "content": "RRF uses k=60"},
        {"chunk_type": "diff", "title": "fix queue", "content": "SKIP LOCKED added"},
    ]
    prompt = build_prompt("what is RRF k?", sources)
    assert "[1] (md) notes.md" in prompt
    assert "[2] (diff) fix queue" in prompt
    assert prompt.endswith("Question: what is RRF k?")
    # source order preserved: [1] before [2]
    assert prompt.index("[1]") < prompt.index("[2]")
