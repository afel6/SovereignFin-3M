"""Turn knowledge-graph triples into AtlasKV question/key/value items, split them by entity,
and score the answers a trained model gives on the held-out items. Standard library only."""

import hashlib
import json
import re
from pathlib import Path

HELD_OUT_SHARE = 0.15
SPLIT_SALT = "sovereignfin-kg-split-v1"
DATASET_NAME = "sovfin_kv"
RESERVED_NAME_PARTS = ("train", "val", "test")
UNIT_SEPARATOR = "\x1f"
HASH_HEX_DIGITS = 8
INVALID_NAME = "The dataset name must not contain 'train', 'val' or 'test': {name!r}."
UNKNOWN_RELATION = "The relation {relation!r} has no question wording."
BAD_TRANSCRIPT = "The transcript does not follow AtlasKV's eval.py format at character {offset}."
UNKNOWN_ANSWERS = "{count} true answers are not in the test items, for example {example!r}."
DIFFERENT_ITEMS = "The two transcripts do not hold the same true answers in the same order."

# relation -> (noun when the tail is the value, noun when the head is the value or None)
RELATION_NOUNS: dict[str, tuple[str, str | None]] = {
    "operates_in_sector": ("sector", "company in the sector"),
    "supplied_by": ("supplier", "customer"),
    "pays_late_to": ("vendor paid late", "late-paying customer"),
    "shares_vendor_with": ("company sharing vendors", None),
    "headquartered_in": ("headquarters location", "company headquartered in"),
    "has_segment": ("business segment", "company with the segment"),
    "offers_product": ("product", "maker"),
    "competes_with": ("competitor", None),
    "faces_risk": ("risk", "company facing the risk"),
    "uses_technology": ("technology", "company using the technology"),
    "has_subsidiary": ("subsidiary", "parent company"),
    "listed_on": ("listing exchange", "company listed on the exchange"),
}

# One block exactly as AtlasKV's eval.py writes it: the output runs to the first "\nTrue answer: ",
# the answer is one line, then the separator line.
_TRANSCRIPT_BLOCK = re.compile(
    r"Model output: ((?:(?!\nTrue answer: ).)*)\nTrue answer: ([^\n]*)\n-------\n", re.DOTALL
)


def is_held_out(entity: str) -> bool:
    """Say whether an entity belongs to the held-out share, by a salted hash of its name."""
    digest = hashlib.sha256((SPLIT_SALT + UNIT_SEPARATOR + entity).encode("utf-8")).hexdigest()
    return int(digest[:HASH_HEX_DIGITS], 16) / 16**HASH_HEX_DIGITS < HELD_OUT_SHARE


def _item(name: str, description_type: str, value: str, noun: str) -> dict[str, str]:
    """Build one item in the AtlasKV data-point shape."""
    return {
        "name": name,
        "description_type": description_type,
        "description": value,
        "Q": f"What is the {noun} of {name}?",
        # One final period, also when the value already ends with one ("Leroy S.A.S.").
        "A": f"The {noun} of {name} is {value}" + ("" if value.endswith(".") else "."),
        "key_string": f"the {noun} of {name}",
    }


def kv_items(triple) -> list[dict[str, str]]:
    """Return the items of one triple: the tail as value, then the head when an inverse exists."""
    relation = str(getattr(triple.relation, "value", triple.relation))
    if relation not in RELATION_NOUNS:
        raise ValueError(UNKNOWN_RELATION.format(relation=relation))
    forward, inverse = RELATION_NOUNS[relation]
    items = [_item(triple.head, forward, triple.tail, forward)]
    if inverse is not None:
        items.append(_item(triple.tail, inverse, triple.head, inverse))
    return items


def split_items(triples) -> tuple[list[dict], list[dict]]:
    """Split items into (train, test); a triple touching a held-out entity goes wholly to test."""
    train: list[dict] = []
    test: list[dict] = []
    for triple in triples:
        held = is_held_out(triple.head) or is_held_out(triple.tail)
        (test if held else train).extend(kv_items(triple))
    return train, test


def _write_json(path: Path, payload) -> None:
    """Write JSON as UTF-8 with a trailing newline and "\\n" line endings."""
    text = json.dumps(payload, ensure_ascii=False, indent=None) + "\n"
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_dataset(triples, out_dir: Path, name: str = DATASET_NAME) -> dict:
    """Write <name>.json (train then test items) and <name>_split.json; return the split info."""
    folded = name.casefold()
    if any(part in folded for part in RESERVED_NAME_PARTS):
        raise ValueError(INVALID_NAME.format(name=name))
    train, test = split_items(triples)
    info = {
        "split_index": len(train),
        "train_items": len(train),
        "test_items": len(test),
        "held_out_share": HELD_OUT_SHARE,
        "salt": SPLIT_SALT,
    }
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / f"{name}.json", train + test)
    _write_json(out_dir / f"{name}_split.json", info)
    return info


def parse_transcript(text: str) -> list[tuple[str, str]]:
    """Read an AtlasKV evaluation transcript into (model output, true answer) pairs.

    Every character must belong to a complete block; anything else raises ValueError.
    """
    pairs = []
    offset = 0
    while offset < len(text):
        block = _TRANSCRIPT_BLOCK.match(text, offset)
        if block is None:
            raise ValueError(BAD_TRANSCRIPT.format(offset=offset))
        pairs.append((block[1].strip(), block[2]))
        offset = block.end()
    return pairs


def normalize(text: str) -> str:
    """Casefold, collapse whitespace, strip, then drop trailing full stops."""
    return re.sub(r"\s+", " ", text.casefold()).strip().rstrip(".")


def exact_match(output: str, answer: str) -> bool:
    """Say whether two texts are equal after normalisation."""
    return normalize(output) == normalize(answer)


def value_found(output: str, value: str) -> bool:
    """Say whether a non-empty value appears in the output, ignoring case."""
    needle = value.casefold()
    return bool(needle) and needle in output.casefold()


def _lcs_length(a: list[str], b: list[str]) -> int:
    """Length of the longest common subsequence of two token lists."""
    row = [0] * (len(b) + 1)
    for token_a in a:
        previous = 0
        for j, token_b in enumerate(b, start=1):
            current = row[j]
            row[j] = previous + 1 if token_a == token_b else max(row[j], row[j - 1])
            previous = current
    return row[len(b)]


def rouge_l(output: str, reference: str) -> float:
    """F1 of the longest common subsequence over casefolded whitespace tokens."""
    out_tokens = output.casefold().split()
    ref_tokens = reference.casefold().split()
    if not out_tokens or not ref_tokens:
        return 0.0
    lcs = _lcs_length(out_tokens, ref_tokens)
    if lcs == 0:
        return 0.0
    precision = lcs / len(out_tokens)
    recall = lcs / len(ref_tokens)
    return 2 * precision * recall / (precision + recall)


def score(pairs: list[tuple[str, str]], values_by_answer: dict[str, set[str]]) -> dict[str, float]:
    """Average exact match, value found and ROUGE-L over (output, answer) pairs.

    Every answer must be a key of values_by_answer; otherwise ValueError, because the transcript
    and the test items disagree and value_found would mean nothing.
    """
    unknown = [a for _, a in pairs if a not in values_by_answer]
    if unknown:
        raise ValueError(UNKNOWN_ANSWERS.format(count=len(unknown), example=unknown[0]))
    n = len(pairs)
    if n == 0:
        return {"n": 0.0, "exact_match": 0.0, "value_found": 0.0, "rouge_l": 0.0}
    exact = sum(exact_match(o, a) for o, a in pairs)
    found = sum(any(value_found(o, v) for v in values_by_answer[a]) for o, a in pairs)
    rouge = sum(rouge_l(o, a) for o, a in pairs)
    return {
        "n": float(n),
        "exact_match": exact / n,
        "value_found": found / n,
        "rouge_l": rouge / n,
    }


def check_same_items(first: list[tuple[str, str]], second: list[tuple[str, str]]) -> None:
    """Raise ValueError unless both runs hold the same true answers in the same order."""
    if [a for _, a in first] != [a for _, a in second]:
        raise ValueError(DIFFERENT_ITEMS)
