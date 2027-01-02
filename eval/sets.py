"""The page sets we score on, and the worked examples for untrained models.

  outside      17 pages made by others (eval/outside.py)
  test         all of data/final/test
  test-small   6 pages per style from test, always the same ones. For models that are
               slow or have a daily limit. It holds more scans and empty pages than
               test does, so never compare a test-small score with a test score.
  val          data/final/val
"""
import hashlib
import json
from pathlib import Path
from typing import List

from . import outside

FINAL = outside.ROOT / "data" / "final"
SETS = ("outside", "test", "test-small", "val")
# Short training pages, never test pages. One UK page with balances and dates left
# blank, one US page with two date columns.
SHOTS = ("uk_calderbrook-010140-p2", "us_redstone-010074-p2")


def read_jsonl(path: Path) -> List[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def small(pairs: List[dict], per_template: int = 6) -> List[dict]:
    """The same pages every time: one scan, one empty page and one page with two
    accounts where the style has them, then ordinary pages."""
    picked = set()
    for t in dict.fromkeys(p["template"] for p in pairs):
        mine = sorted((p for p in pairs if p["template"] == t),
                      key=lambda p: hashlib.sha256(p["id"].encode()).hexdigest())
        wanted = [lambda p: p["scan"] is not None and p["target"]["transactions"],
                  lambda p: not p["target"]["transactions"],
                  lambda p: len(p["openings"]) > 1]
        first = [next(filter(w, mine), None) for w in wanted]
        plain = [p for p in mine if p["scan"] is None and p["target"]["transactions"]]
        ids = list(dict.fromkeys(p["id"] for p in [*filter(None, first), *plain]))
        picked.update(ids[:per_template])
    return [p for p in pairs if p["id"] in picked]


def load_set(name: str) -> List[dict]:
    if name == "outside":
        return outside.load()
    if name == "test-small":
        return small(load_set("test"))
    if name not in SETS:
        raise ValueError(f"unknown set {name!r}")
    return read_jsonl(FINAL / name / "pairs.jsonl")


def load_shots() -> List[dict]:
    by_id = {p["id"]: p for p in read_jsonl(FINAL / "train" / "pairs.jsonl")}
    return [by_id[i] for i in SHOTS]
