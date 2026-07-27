from app.search import rrf_fuse


def test_consensus_beats_single_top_rank():
    # "b" is mid-rank in BOTH lists; "a" and "x" are top of one list each.
    # With k=60 consensus wins: 2/(60+2) > 1/(60+1).
    fused = rrf_fuse([["a", "b", "c"], ["x", "b", "y"]], k=60)
    assert fused[0] == "b"


def test_disjoint_lists_keep_rank_order():
    fused = rrf_fuse([["a", "b"], []], k=60)
    assert fused == ["a", "b"]


def test_empty():
    assert rrf_fuse([[], []], k=60) == []
