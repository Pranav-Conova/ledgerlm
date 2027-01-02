"""The final data: one recipe, three parts that share no statement.

    python -m gen.splits train        build one part (also: val, test)
    python -m gen.splits --check      look for leaks between the built parts

  train  what the model learns from
  val    watched during training, to see when to stop
  test   scored only at the end; the only part with the held-out template

Parts are split by seed, because the same seed gives the same transactions in
every template of a region. Seeds 0-99 were used while writing the generator, so
no part uses them. To get more training data, raise n: old pages stay the same.
"""
import argparse
import hashlib
import json
from pathlib import Path

from . import build
from .templates import HELD_OUT, TEMPLATES

ROOT = Path("data/final")
SCAN_SHARE = 0.1
PARTS = {                       # first seed, statements per template, templates
    "train": (10_000, 200, [*TEMPLATES]),
    "val": (20_000, 10, [*TEMPLATES]),
    "test": (30_000, 30, [*TEMPLATES, *HELD_OUT]),
}


def build_part(part: str, root: Path = ROOT, workers: int = 4) -> None:
    seed, n, templates = PARTS[part]
    build.main(["--seed", str(seed), "--n", str(n), "--out", str(root / part),
                "--scan-share", str(SCAN_SHARE), "--workers", str(workers), "--templates", *templates])


def find_leaks(parts: dict) -> list:
    """parts: {name: pairs}. Returns one message per problem."""
    bad, seeds, texts = [], {}, {}
    for name, pairs in parts.items():
        for p in pairs:
            for kind, seen, key in (("seed", seeds, p["seed"]), ("page text", texts, p["input"])):
                if seen.setdefault(key, name) != name:
                    bad.append(f"{p['id']}: {kind} is in both {seen[key]} and {name}")
            if p["template"] in HELD_OUT and name != "test":
                bad.append(f"{p['id']}: held-out template in {name}")
    return bad


def check(root: Path = ROOT) -> None:
    parts = {}
    for name in PARTS:
        data = (root / name / "pairs.jsonl").read_bytes()
        pairs = parts[name] = [json.loads(line) for line in data.decode("utf-8").split("\n") if line]
        print(f"{name:6}{len(pairs):6} pages {sum(len(p['target']['transactions']) for p in pairs):7} rows "
              f"{sum(p['scan'] is not None for p in pairs):5} scans  sha256 {hashlib.sha256(data).hexdigest()[:16]}")
    leaks = find_leaks(parts)
    if leaks:
        raise SystemExit("\n".join([f"{len(leaks)} leaks", *leaks[:10]]))
    print("no leaks: no shared seed, no shared page, held-out template only in test")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("part", nargs="?", choices=list(PARTS))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if a.part:
        build_part(a.part, workers=a.workers)
    if a.check:
        check()
    if not (a.part or a.check):
        ap.error("name a part or use --check")
