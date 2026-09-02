import re
import difflib

# Common nickname mappings for name deduplication
NICKNAME_MAP = {
    "bob": "robert",
    "bobby": "robert",
    "rob": "robert",
    "bill": "william",
    "billy": "william",
    "will": "william",
    "jim": "james",
    "jimmy": "james",
    "mike": "michael",
    "dave": "david",
    "dan": "daniel",
    "danny": "daniel",
    "tom": "thomas",
    "tommy": "thomas",
    "chris": "christopher",
    "dick": "richard",
    "rick": "richard",
}


def _normalize(s: str) -> str:
    tokens = re.findall(r"\w+", s.lower())
    normalized_tokens = [NICKNAME_MAP.get(t, t) for t in tokens]
    return " ".join(normalized_tokens)


def ratio(s1: str, s2: str) -> float:
    n1, n2 = _normalize(s1), _normalize(s2)
    return difflib.SequenceMatcher(None, n1, n2).ratio() * 100.0


def token_sort_ratio(s1: str, s2: str) -> float:
    t1 = " ".join(sorted(re.findall(r"\w+", _normalize(s1))))
    t2 = " ".join(sorted(re.findall(r"\w+", _normalize(s2))))
    return difflib.SequenceMatcher(None, t1, t2).ratio() * 100.0


def partial_ratio(s1: str, s2: str) -> float:
    n1, n2 = _normalize(s1), _normalize(s2)
    if not n1 or not n2:
        return 0.0
    if n1 in n2 or n2 in n1:
        return 100.0
    return ratio(s1, s2)
