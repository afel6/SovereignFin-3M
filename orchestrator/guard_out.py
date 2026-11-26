"""Checks a draft answer before it is returned and normalises every final result.

The check refuses leaks, removes links and unknown citation labels, drops sentences whose
numbers the cited evidence does not back, renumbers the citations and cuts a short window
of each cited evidence text.
"""

import bisect
import re
from collections.abc import Callable, Mapping, Sequence

from orchestrator import date_tokens, messages, numbers, safety
from orchestrator import evidence as evidence_mod
from orchestrator.state import CitationDict, DraftDict, Evidence, Result

_MARKER = re.compile(r"\[E(\d+)\]")
_GROUP_LIST = re.compile(r"\[E\d+(?:\s*,\s*E\d+)+\]")
_GROUP_PART = re.compile(r"E\d+")
_CITED_GROUP = re.compile(r"(?:\[E\d+\])+[.!?]?")
_SPACES = re.compile(r" {2,}")


def _result(
    outcome: str, answer: str, citations: list[CitationDict], warnings: list[str]
) -> Result:
    return {
        "answer": answer,
        "outcome": outcome,  # type: ignore[typeddict-item]
        "citations": citations,
        "chart": None,
        "route": [],
        "warnings": warnings,
    }


def _not_found(warnings: Sequence[str] = ()) -> Result:
    return _result("not_found", messages.NOT_FOUND, [], list(warnings))


def _split_groups(match: re.Match[str]) -> str:
    return "".join(f"[{part}]" for part in _GROUP_PART.findall(match.group(0)))


def _cited_labels(text: str, labels: Mapping[str, Evidence]) -> list[str]:
    """Known labels cited in the text, once each, in first-citation order."""
    found = (f"E{n}" for n in _MARKER.findall(text))
    return list(dict.fromkeys(label for label in found if label in labels))


def _drop_unknown(text: str, labels: Mapping[str, Evidence]) -> str:
    return _MARKER.sub(lambda m: m.group(0) if f"E{m.group(1)}" in labels else "", text)


def _segments(text: str) -> list[str]:
    """Split after each citation group; text after the last group is one uncited segment."""
    parts: list[str] = []
    position = 0
    for match in _CITED_GROUP.finditer(text):
        parts.append(text[position : match.end()])
        position = match.end()
    if text[position:].strip():
        parts.append(text[position:])
    return parts


def _segment_ok(segment: str, labels: Mapping[str, Evidence], question: str) -> bool:
    cited = _cited_labels(segment, labels)
    if not cited:
        found = numbers.extract(segment)
        return not (found.numbers or found.dates or found.labels)
    texts = [labels[label]["text"] for label in cited]
    return not numbers.unsupported(segment, texts, question)


def _prune(text: str, labels: Mapping[str, Evidence], question: str) -> tuple[str, bool]:
    segments = _segments(text)
    kept = [s for s in segments if _segment_ok(s, labels, question)]
    return "".join(kept), len(kept) < len(segments)


def _second_pass_ok(text: str, labels: Mapping[str, Evidence], question: str) -> bool:
    cited = _cited_labels(text, labels)
    if not text.strip() or not cited:
        return False
    texts = [labels[label]["text"] for label in cited]
    return all(not numbers.unsupported(s, texts, question) for s in _segments(text))


def _source_offset(text: str, offset: int, transform: Callable[[str], str]) -> int:
    """Map an offset in transform(text) to text: the last i with len(transform(text[:i])) <= it."""
    if transform(text) == text:
        return offset

    def length(i: int) -> int:
        return len(transform(text[:i]))

    return bisect.bisect_right(range(len(text) + 1), offset, key=length) - 1


def _find_folded(token: str, folded_text: str) -> int | None:
    """Offset in folded_text of the token, both compared casefolded."""
    found = folded_text.casefold().find(token.casefold())
    return _source_offset(folded_text, found, str.casefold) if found >= 0 else None


def _figure_position(segment: str, etext: str) -> int | None:
    """Start of the first evidence figure backing a number of the segment, else None."""
    declared = numbers.declared_scale(etext)
    for n in numbers.extract(segment).numbers:
        if n.is_year:
            continue
        for m in numbers.extract(etext).numbers:
            if numbers.matches(n, m, declared):
                return m.start
    return None


def _fallback_position(segment: str, etext: str) -> int | None:
    tokens = numbers.extract(segment)
    evidence_dates = numbers.extract(etext).dates
    for d in tokens.dates:
        for x in evidence_dates:
            if date_tokens.backs(x, d):
                return x.start
    folded = numbers.fold(etext)
    words = [d.raw for d in tokens.dates] + list(tokens.labels)
    words += [n.raw for n in tokens.numbers if n.is_year]
    for word in words:
        position = _find_folded(word, folded)
        if position is not None:
            return position
    return None


def _position(label: str, segments: Sequence[str], etext: str) -> int | None:
    """Offset in numbers.fold(etext) of what a citing segment states, else None."""
    marker = f"[{label}]"
    citing = [s for s in segments if marker in s]
    for segment in citing:
        position = _figure_position(segment, etext)
        if position is not None:
            return position
    for segment in citing:
        position = _fallback_position(segment, etext)
        if position is not None:
            return position
    return None


def _citation(label: str, evidence: Evidence, segments: Sequence[str]) -> CitationDict:
    text = evidence["text"]
    position = _position(label, segments, text)
    if position is not None:
        # numbers.fold uncached, so the prefixes do not crowd whole texts out of its cache
        position = _source_offset(text, position, numbers.fold.__wrapped__)
    return {
        "id": evidence["id"],
        "source": evidence["source"],
        "ticker": evidence["ticker"],
        "text": evidence_mod.window(text, position),
    }


def _checked_view(text: str, labels: Mapping[str, Evidence]) -> str:
    """The text as the check reads it: groups split, links stripped, unknown labels removed."""
    grouped = _GROUP_LIST.sub(_split_groups, text)
    cited_texts = [labels[label]["text"] for label in _cited_labels(grouped, labels)]
    return _drop_unknown(safety.strip_links(grouped, cited_texts), labels)


def through_last_citation(text: str, labels: Mapping[str, Evidence]) -> str:
    """The checked view up to its last known citation; the uncited text after it is dropped."""
    known = _checked_view(text, labels)
    ends = [match.end() for match in _CITED_GROUP.finditer(known)]
    return known[: ends[-1]] if ends else ""


def _renumber(text: str, order: Sequence[str]) -> str:
    numbering = {label: k for k, label in enumerate(order, start=1)}
    return _MARKER.sub(lambda m: f"[{numbering[f'E{m.group(1)}']}]", text)


def check(draft: DraftDict, labels: Mapping[str, Evidence], question: str) -> Result:
    """Verify a draft answer against its evidence and return the final reply fields."""
    if draft["outcome"] == "not_found":
        return _not_found()
    answer = draft["answer"]
    if safety.leaks_secret(answer):
        return _result("refused", messages.REFUSED, [], [])
    text = _checked_view(answer, labels)
    if not _cited_labels(text, labels):
        return _not_found([messages.W_UNVERIFIED])
    kept, pruned = _prune(text, labels, question)
    warnings = [messages.W_PRUNED] if pruned else []
    if not _second_pass_ok(kept, labels, question):
        return _not_found([*warnings, messages.W_UNVERIFIED])
    return _answered(kept, labels, warnings)


def _answered(text: str, labels: Mapping[str, Evidence], warnings: list[str]) -> Result:
    """Cite the known labels of the text in first-citation order, renumber it and leak-check it."""
    order = _cited_labels(text, labels)
    segments = _segments(text)
    citations = [_citation(label, labels[label], segments) for label in order]
    final = _SPACES.sub(" ", _renumber(text, order)).strip()
    if safety.leaks_secret(final):
        return _result("refused", messages.REFUSED, [], [])
    return _result("answered", final, citations, warnings)


def unchecked(draft: DraftDict, labels: Mapping[str, Evidence], question: str) -> Result:
    """Return a draft with its known citations but without pruning or number checks.

    Serves the evaluation's ablation of the answer check; `question` is unused so this can
    stand in for `check`.
    """
    if draft["outcome"] == "not_found":
        return _not_found()
    answer = draft["answer"]
    if safety.leaks_secret(answer):
        return _result("refused", messages.REFUSED, [], [])
    return _answered(_checked_view(answer, labels), labels, [])


def seal(result: Result) -> Result:
    """Return a copy of a final result that obeys the reply rules for its outcome."""
    sealed = _result(
        result["outcome"],
        result["answer"],
        list(result["citations"]),
        list(dict.fromkeys(result["warnings"])),
    )
    sealed["chart"] = result["chart"]
    sealed["route"] = list(result["route"])
    if sealed["outcome"] == "answered" and not sealed["citations"]:
        sealed["outcome"] = "not_found"
        sealed["answer"] = messages.NOT_FOUND
    if sealed["outcome"] != "answered":
        sealed["citations"] = []
        sealed["chart"] = None
    return sealed
