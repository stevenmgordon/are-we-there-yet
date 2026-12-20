"""Starter tokenizer (missing Unicode NFKC normalization and casefolding)."""

from __future__ import annotations

import re


def tokenize(text: str) -> list[str]:
    # BUG: basic ASCII lower + split misses Unicode NFKC/casefold and punctuation.
    return re.findall(r"[a-z0-9]+", text.lower())
