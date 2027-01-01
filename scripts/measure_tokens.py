"""Count real Qwen3 tokens for every (page text -> JSON) training pair.

    python scripts/measure_tokens.py data/synthetic/v2/pairs.jsonl

Counts the whole training example: system prompt + page text + JSON answer,
wrapped in Qwen's chat format. The system prompt is a draft (the final one is
written in Phase 3), so leave some headroom.
"""
import argparse
import json
from collections import defaultdict

from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

MODEL = "Qwen/Qwen3-4B-Instruct-2507"
SYSTEM = (
    "Extract every transaction from this bank statement page as JSON. "
    "Return one object with a \"transactions\" list. Each transaction has: account, date (YYYY-MM-DD), "
    "raw_narration, clean_merchant, payment_mode, reference_id, debit, credit, running_balance, "
    "category, tax_deductible_flag. Keep the printed order. Use null for a reference_id or "
    "running_balance that is not printed. Give the account number only if the page lists transactions of "
    "more than one account, otherwise null. Do not include totals or brought/carried forward lines."
)
CHAT = ("<|im_start|>system\n{s}<|im_end|>\n<|im_start|>user\n{u}<|im_end|>\n"
        "<|im_start|>assistant\n{a}<|im_end|>\n")


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs")
    ap.add_argument("--limit", type=int, default=4096)
    args = ap.parse_args()

    tok = Tokenizer.from_file(hf_hub_download(MODEL, "tokenizer.json")).compile()  # tokenizers >= 1.0
    count = lambda texts: [len(x.ids) for x in tok.encode_batch(texts, add_special_tokens=False)]   # multi-threaded
    with open(args.pairs, encoding="utf8") as f:
        pairs = [json.loads(line) for line in f]

    print(f"{len(pairs)} pages, system prompt {count([SYSTEM])[0]} tokens, limit {args.limit}")
    n_in = count([p["input"] for p in pairs])
    styles = {
        "compact": dict(separators=(",", ":")),
        "default": {},
        "indent=1": dict(indent=1),
    }
    for style, kw in styles.items():
        by = defaultdict(list)
        answers = [json.dumps(p["target"], ensure_ascii=False, **kw) for p in pairs]
        totals = count([CHAT.format(s=SYSTEM, u=p["input"], a=x) for p, x in zip(pairs, answers)])
        for p, total, i, o in zip(pairs, totals, n_in, count(answers)):
            rec = (total, i, o, len(p["target"]["transactions"]), p["id"])
            by[p["template"]].append(rec)
            by["ALL"].append(rec)
        print(f"\nJSON style: {style}")
        print(f"{'template':16}{'pages':>6}{'median':>8}{'p95':>7}{'max':>7}{'over':>6}{'max_in':>8}{'max_out':>8}{'out/row':>9}  longest (rows)")
        for name, rs in by.items():
            t = [r[0] for r in rs]
            top = max(rs)
            print(f"{name:16}{len(rs):6}{pct(t, .5):8}{pct(t, .95):7}{top[0]:7}{sum(x > args.limit for x in t):6}"
                  f"{max(r[1] for r in rs):8}{max(r[2] for r in rs):8}{sum(r[2] for r in rs) / sum(r[3] for r in rs):9.1f}"
                  f"  {top[4]} ({top[3]})")


if __name__ == "__main__":
    main()
