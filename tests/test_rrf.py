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


def test_k_controls_the_tradeoff_between_top_rank_and_consensus():
    """Documents WHERE k matters: only at very small values.

    A is rank 1 in one list; B is rank 3 in both. Small k rewards being top of a
    single list, larger k rewards agreement — and the crossover sits between k=1
    and k=2, which is why a sweep starting at 10 shows a flat line.
    """
    one, both = ["A", "x", "B"], ["y", "z", "B"]
    assert rrf_fuse([one, both], k=1)[0] == "A"  # tie broken toward the rank-1 hit
    assert rrf_fuse([one, both], k=2)[0] == "B"  # consensus already wins by k=2
    assert rrf_fuse([one, both], k=60)[0] == "B"
