"""Phase 0: confirm each API key in .env works. Never prints the keys.

Usage:
  .venv/Scripts/python -I scripts/check_keys.py
"""
import json
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import dotenv_values

ENV = dotenv_values(Path(__file__).resolve().parent.parent / ".env")


def get(url: str, headers: dict) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}


def check_hf() -> None:
    from huggingface_hub import HfApi

    api = HfApi(token=ENV["HF_TOKEN"])
    who = api.whoami()
    print(f"HF token      : OK (user={who['name']}, role={who.get('auth', {}).get('accessToken', {}).get('role')})")
    try:
        info = api.dataset_info("mitulshah/transaction-categorization")
        files = [s.rfilename for s in info.siblings]
        print(f"HF gated data : OK, access granted ({len(files)} files: {files[:6]})")
    except Exception as e:  # GatedRepoError etc.
        print(f"HF gated data : NO ACCESS ({type(e).__name__})")


def check_gemini() -> None:
    code, body = get(
        "https://generativelanguage.googleapis.com/v1beta/models",
        {"x-goog-api-key": ENV["GEMINI_API_KEY"]},
    )
    names = [m["name"] for m in body.get("models", [])]
    print(f"Gemini key    : {'OK' if code == 200 else f'FAILED (HTTP {code})'}"
          + (f", {len(names)} models" if names else ""))


def check_nvidia() -> None:
    code, body = get(
        "https://integrate.api.nvidia.com/v1/models",
        {"Authorization": f"Bearer {ENV['NVIDIA_API_KEY']}"},
    )
    ids = [m["id"] for m in body.get("data", [])]
    qwen = [i for i in ids if "qwen" in i.lower()]
    print(f"NVIDIA key    : {'OK' if code == 200 else f'FAILED (HTTP {code})'}"
          + (f", {len(ids)} models, qwen: {qwen[:8]}" if ids else ""))


if __name__ == "__main__":
    check_hf()
    check_gemini()
    check_nvidia()
