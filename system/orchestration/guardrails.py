# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Deterministic, provider-independent collaboration output limits."""
import re

WORD = re.compile(r"[\w'-]+", re.UNICODE)
MAX_CHARS = 14000
TURN_SECONDS = 900


def terms(text):
    return [m.group().casefold() for m in WORD.finditer(text)]


def similar_contribution(a, b):
    """Conservative near-duplicate test; not a semantic correctness judgment."""
    a, b = terms(a), terms(b)
    if min(len(a), len(b)) < 35:
        return False
    x = set(zip(a, a[1:], a[2:], a[3:]))
    y = set(zip(b, b[1:], b[2:], b[3:]))
    return bool(x and y and len(x & y) / len(x | y) >= .70)


def safe_prefix(text, names, max_chars=MAX_CHARS, own_names=()):
    """Return the accepted prefix and reason, before a fabricated speaker or loop.

    Detect only explicit speaker headers on new lines and long repeated spans;
    ordinary references to another model in a sentence remain valid.
    """
    # Some chat models echo their own label before otherwise useful prose.
    own = '|'.join(re.escape(n) for n in sorted(set(own_names), key=len, reverse=True) if n)
    if own:
        text = re.sub(r'(?i)\A\s*(?:\*\*|__)?(?:' + own + r')(?:\*\*|__)?[ \t]*:[ \t]*(?:\*\*|__)?[ \t]*', '', text, count=1)
    boundary, reason = len(text), None
    if len(text) > max_chars:
        boundary, reason = max_chars, 'Response length limit'
    labels = [re.escape(n) for n in sorted(set(names), key=len, reverse=True) if n]
    labels += [r'Agent\s+\d+', r'Team\s+Lead', r'Human(?:\s+Participant)?', 'Assistant', 'User']
    pattern = r'(?im)^\s*(?:#{1,6}\s*|[-•]\s*)?(?:\*\*|__)?(?:' + '|'.join(labels) + r')(?:\*\*|__)?\s*:\s*(?:\*\*|__)?'
    for match in re.finditer(pattern, text):
        # Strip an opening self-label only through the prompt; never permit a
        # simulated next speaker, including a label on the first line.
        if match.start() < boundary:
            boundary, reason = match.start(), 'Simulated speaker boundary'
        break
    matches = list(WORD.finditer(text[:boundary]))
    tokens = [m.group().casefold() for m in matches]
    window = 18
    seen = {}
    for i in range(len(tokens) - window + 1):
        key = tuple(tokens[i:i+window])
        first = seen.get(key)
        if first is not None and i - first >= window:
            # An exact repeated 18-word span is a strong loop signal.
            boundary, reason = matches[i].start(), 'Repeated passage detected'
            break
        seen.setdefault(key, i)
    return text[:boundary], reason


def context_excerpt(text, limit):
    if len(text) <= limit:
        return text
    first = max(1, limit * 2 // 3)
    return text[:first] + '\n[Earlier contribution abbreviated]\n' + text[-(limit-first):]


# A conservative format check, used before any spoken text is released.
# Only retry a discussion turn once; never trap an uncooperative model in retries.
REPORT_OPENING = re.compile(
    r"\A\s*(?:(?:#{1,6}\s+)?(?:\*\*|__)?(?:analysis(?: of (?:the )?objective)?|assumptions|objective|introduction|overview|definition of control)\s*(?:\*\*|__)?\s*:|(?:[-*•]\s+|\d+[.)]\s+))",
    re.I,
)

def report_opening(text):
    return bool(REPORT_OPENING.match(text))
