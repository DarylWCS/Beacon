"""Ranking for catalogue search.

Pure and dialect-free on purpose. The corpus is small enough to rank in Python
(~120 tables and ~10,000 columns at the end state), and doing it here rather than in
SQL means it behaves identically on Postgres and on the SQLite used by the tests, is
unit-testable, and can be tuned without a migration.

Deliberately *not* embeddings. The queries that matter here are full of identifiers --
`cpy_cd`, `dly_seq`, `pick_qty` -- where lexical overlap beats vector similarity, and
an exact column-name match should win outright rather than compete on cosine distance.
That decision is recorded in the design spec with the trigger for revisiting it.

The caller does a cheap SQL prefilter (`search_text ILIKE` per token, capped) and hands
the rows here. See app/ai/tools/catalog.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Words that carry no signal in a question about a data model. Kept short on purpose:
# over-trimming loses real terms (a "count" column, a "date" column).
_STOPWORDS = frozenset({
    "the", "a", "an", "of", "in", "on", "for", "by", "to", "and", "or", "is", "are",
    "was", "were", "be", "do", "does", "did", "show", "me", "what", "which", "how",
    "many", "much", "list", "get", "give", "find", "all", "any", "with", "from",
    "that", "this", "there", "it", "i", "we", "you", "please", "can", "could",
})

# Scores. Relative order is what matters, not the absolute numbers.
_EXACT_NAME = 8        # a token IS the table/column/term name -- almost always the answer
_NAME_PART = 4         # a token appears as a whole word inside the name
_LABEL_WORD = 3        # whole word in the human label
_TEXT_WORD = 2         # whole word anywhere in the searchable text
_TEXT_SUBSTR = 1       # substring only -- weakest signal
_ALL_TOKENS_BONUS = 2  # every token in the query matched something
_GLOSSARY_BONUS = 1    # a term is cheap to read and orients the model

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Hit:
    kind: str            # 'table' | 'column' | 'term' | 'example'
    ref: str             # 'ct_events.perform_a_pick_raw', '...#pick_qty', 'PR', an example id
    name: str            # the bare identifier: table_name, column name, or term
    label: str           # what the model sees as the title
    context: str         # one line of detail
    search_text: str     # lowercased haystack assembled at write time


def tokenize(query: str) -> list[str]:
    """Lowercase alphanumeric tokens, stopwords and 1-character tokens dropped.

    Also splits snake_case and camelCase, so `pick_qty` and `pickQty` both yield
    ['pick', 'qty'] and match a question phrased either way.
    """
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", query)
    raw = _TOKEN_RE.findall(spaced.lower())
    return [t for t in raw if len(t) > 1 and t not in _STOPWORDS]


def _variants(token: str) -> tuple[str, ...]:
    """The token plus a naive singular, so 'picks' matches `pick` and 'PRs' matches `PR`.

    People ask in plurals constantly ("how many picks", "which PRs") while schemas are
    named in the singular, and without this those questions score zero. Deliberately
    crude: a wrong singular costs nothing because every variant only ever adds a match.
    """
    if len(token) > 3 and token.endswith("ies"):
        return (token, token[:-3] + "y")
    if len(token) > 3 and token.endswith("ses"):
        return (token, token[:-2], token[:-1])
    if len(token) > 2 and token.endswith("s") and not token.endswith("ss"):
        return (token, token[:-1])
    return (token,)


def _whole_word(token: str, haystack: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", haystack) is not None


def score_hit(tokens: list[str], hit: Hit) -> int:
    """Score one hit against the query tokens. Zero means no match at all."""
    if not tokens:
        return 0
    name = hit.name.lower()
    label = hit.label.lower()
    text = hit.search_text.lower()
    # A name like `pick_qty` should match the token `pick` as a whole word, so compare
    # against a separator-normalised form as well as the raw one.
    name_words = name.replace(".", " ").replace("_", " ").replace("-", " ")

    total = 0
    matched = 0
    for t in tokens:
        best = 0
        for v in _variants(t):
            if v == name or v == name.replace("_", ""):
                best = max(best, _EXACT_NAME)
            elif _whole_word(v, name_words):
                best = max(best, _NAME_PART)
            elif _whole_word(v, label):
                best = max(best, _LABEL_WORD)
            elif _whole_word(v, text):
                best = max(best, _TEXT_WORD)
            elif v in text:
                best = max(best, _TEXT_SUBSTR)
        if best:
            matched += 1
            total += best

    if total == 0:
        return 0
    if matched == len(tokens):
        total += _ALL_TOKENS_BONUS
    if hit.kind == "term":
        total += _GLOSSARY_BONUS
    return total


def rank_hits(query: str, rows: list[Hit], limit: int = 10) -> list[Hit]:
    """Best matches first. Ties break on label so the order is stable across runs."""
    tokens = tokenize(query)
    if not tokens:
        return []
    scored = [(score_hit(tokens, h), h) for h in rows]
    scored = [(s, h) for s, h in scored if s > 0]
    scored.sort(key=lambda sh: (-sh[0], sh[1].label))
    return [h for _, h in scored[:limit]]
