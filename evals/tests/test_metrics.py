import math

from evals.metrics import capped_recall_at_k, ndcg_at_k, percentile, recall_at_k, reciprocal_rank, set_prf


def test_recall_and_rr():
    rel = {"a": 3, "b": 2, "c": 1}
    assert recall_at_k(["a", "x", "c"], rel, 3) == 2 / 3
    assert capped_recall_at_k(["a", "b"], rel, 2) == 1.0
    assert reciprocal_rank(["x", "c", "b"], rel) == 1 / 3  # c is only grade 1
    assert reciprocal_rank(["x"], rel) == 0.0


def test_ndcg_perfect_and_partial():
    rel = {"a": 3, "b": 2}
    assert ndcg_at_k(["a", "b", "z"], rel, 3) == 1.0
    swapped = ndcg_at_k(["b", "a"], rel, 2)
    assert 0 < swapped < 1
    expected = (3 + 7 / math.log2(3)) / (7 + 3 / math.log2(3))
    assert abs(swapped - expected) < 1e-9


def test_percentile_and_prf():
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile([1, 2, 3, 4], 95) == 4
    assert set_prf(set(), set()) == (1.0, 1.0, 1.0)
    assert set_prf({"a"}, {"a", "b"}) == (1.0, 0.5, 2 / 3)
