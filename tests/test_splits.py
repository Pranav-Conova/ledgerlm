from gen import splits
from gen.build import build_statement
from gen.templates import HELD_OUT


def test_parts_use_separate_fresh_seeds():
    ranges = [set(range(seed, seed + n)) for seed, n, _ in splits.PARTS.values()]
    assert len(set().union(*ranges)) == sum(map(len, ranges))
    assert min(map(min, ranges)) >= 100         # 0-99 were used during development
    for name, (_, _, templates) in splits.PARTS.items():
        assert bool(set(HELD_OUT) & set(templates)) == (name == "test")


def test_find_leaks():
    a, b = (build_statement("us_harborview", s, 0)[1] for s in (1, 2))
    held = build_statement("us_ridgeway", 3, 0)[1]
    assert splits.find_leaks({"train": a, "val": b, "test": held}) == []
    assert any("seed" in m for m in splits.find_leaks({"train": a, "test": build_statement("us_larkmoor", 1, 0)[1]}))
    copied = [{**p, "seed": 9} for p in a]
    assert any("page text" in m for m in splits.find_leaks({"train": a, "test": copied}))
    assert any("held-out" in m for m in splits.find_leaks({"train": held}))
