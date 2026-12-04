from eval.metrics import mrr, ndcg_at_k, recall_at_k


def test_recall():
    assert recall_at_k([1, 2, 3, 4], {2, 9}, k=3) == 0.5


def test_mrr():
    assert mrr([5, 6, 7], {7}) == 1 / 3
    assert mrr([5, 6], {9}) == 0.0


def test_ndcg_perfect_and_worse():
    grades = {1: 2, 2: 1}
    assert ndcg_at_k([1, 2, 3], grades, k=3) == 1.0
    assert ndcg_at_k([3, 2, 1], grades, k=3) < 1.0
