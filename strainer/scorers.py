#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Markup scoring functions.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import hashlib
from collections.abc import Mapping
from typing import Any, TypedDict, cast

from bs4 import BeautifulSoup
from bs4.element import Comment, Doctype, NavigableString, ProcessingInstruction, Tag

from . import patterns

# scores for individual tags
class Candidate(TypedDict):
    score: float
    el: Tag


def _structural_key(root: Tag) -> bytes:
    """Hash a tree iteratively, avoiding Tag.__eq__ and recursion limits."""
    digest = hashlib.sha256()

    def write(kind: bytes, value: bytes) -> None:
        digest.update(kind)
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)

    stack: list[tuple[Any, bool]] = [(root, False)]
    while stack:
        node, closing = stack.pop()
        if closing:
            write(b"E", b"")
            continue
        if isinstance(node, Tag):
            write(b"T", (node.name or "").encode("utf-8", "surrogatepass"))
            write(b"A", b"")
            for name, value in sorted(node.attrs.items(), key=lambda item: str(item[0])):
                write(b"N", str(name).encode("utf-8", "surrogatepass"))
                write(b"V", repr(value).encode("utf-8", "surrogatepass"))
            write(b"C", b"")
            stack.append((node, True))
            stack.extend((child, False) for child in reversed(list(node.children)))
        else:
            write(b"S", type(node).__name__.encode("ascii", "ignore"))
            write(b"X", str(node).encode("utf-8", "surrogatepass"))
    return digest.digest()


class CandidateIndex:
    """Private iterative grouping metadata for a public plain candidate dict."""

    def __init__(self) -> None:
        self.records: dict[bytes, Candidate] = {}
        self.representatives: dict[bytes, Tag] = {}
        self.by_identity: dict[int, Candidate] = {}


CandidateMapping = Mapping[Tag, Candidate]


def _index_tree(soup: Tag, candidates: CandidateMapping) -> CandidateIndex:
    """Build occurrence aliases from current candidates without global state."""
    index = CandidateIndex()
    structural_records = {_structural_key(tag): record for tag, record in candidates.items()}
    for tag, record in candidates.items():
        structural = _structural_key(tag)
        index.records[structural] = record
        index.representatives[structural] = tag
        index.by_identity[id(tag)] = record

    pending: list[Tag] = [soup]
    while pending:
        element = pending.pop()
        matching = structural_records.get(_structural_key(element))
        if matching is not None:
            index.by_identity[id(element)] = matching
        pending.extend(child for child in element.children if isinstance(child, Tag))
    return index


element_bias = {
    "blockquote": 3,
    "div": 5,
    "small": -2,
    "form": -3,
    "table": 15,
    "th": 10,
}


def link_density(el: Tag) -> float:
    """Return a ratio between link text and regular text inside an element."""
    link_length = len(
        "".join(link.get_text(strip=True) or "" for link in el.find_all("a"))
    )
    text_length = len(el.get_text(strip=True))
    return float(link_length) / max(text_length, 1)


def aria(el: Tag) -> int:
    """Score an element based on ARIA attributes."""
    score = 0
    for attribute in patterns.aria_positive:
        if attribute in el.attrs:
            score += 10
    for attribute in patterns.aria_negative:
        if attribute in el.attrs:
            score -= 20
    return score


def semantic(el: Tag) -> int:
    """Score an element based on attribute values."""
    score = 0
    if "class" in el.attrs:
        classes = el.get("class")
        class_values = (
            [classes] if isinstance(classes, str)
            else list(classes) if classes is not None
            else []
        )
        for value in class_values:
            class_name = str(value)
            score -= 25 * len(patterns.negative.findall(class_name))
            score += 25 * len(patterns.positive.findall(class_name))

    if "id" in el.attrs:
        identifier = str(el["id"])
        score -= 25 * len(patterns.negative.findall(identifier))
        score += 25 * len(patterns.positive.findall(identifier))

    if el.name in patterns.formatting_tags:
        score -= 25
    return score


def singleton(el: Tag) -> int:
    """Score an individual element."""
    score = semantic(el) + aria(el)
    if el.name in element_bias:
        score += element_bias[el.name]
    return score


def _text_blocks(
    soup: Tag, min_text_length: int
) -> tuple[dict[Tag, Candidate], CandidateIndex]:
    candidates: dict[Tag, Candidate] = {}
    index = CandidateIndex()

    def candidate(el: Tag) -> Candidate:
        identity = id(el)
        existing = index.by_identity.get(identity)
        if existing is not None:
            return existing
        structural = _structural_key(el)
        record = index.records.get(structural)
        if record is None:
            record = {"score": singleton(el), "el": el}
            index.records[structural] = record
            index.representatives[structural] = el
            candidates[el] = record
        index.by_identity[identity] = record
        return record

    for el in soup.find_all(patterns.text_blocks):
        parent = el.parent
        if not isinstance(parent, Tag):
            continue
        grandparent = parent.parent if isinstance(parent.parent, Tag) else None
        inner_text = el.get_text(strip=True)

        if not inner_text or len(inner_text) < min_text_length:
            continue

        parent_candidate = candidate(parent)
        grandparent_candidate = candidate(grandparent) if grandparent is not None else None
        el_candidate = candidate(el)

        score = 1
        score += len(inner_text.split(","))
        score += min(len(inner_text) // 100, 3)
        score += singleton(el)
        el_candidate["score"] += score
        parent_candidate["score"] += score
        if grandparent_candidate is not None:
            grandparent_candidate["score"] += score / 2.0

    return candidates, index


def text_blocks(soup: Tag, min_text_length: int = 25) -> dict[Tag, Candidate]:
    """Score text blocks into an independent plain dict."""
    candidates, _ = _text_blocks(soup, min_text_length)
    return candidates


def highest(candidates: CandidateMapping) -> Candidate | None:
    """Return the highest-scoring candidate; ties keep insertion order."""
    result = sorted(
        candidates.values(), key=lambda candidate: candidate["score"], reverse=True
    )
    return result[0] if result else None


def _container_for_best(el: Tag) -> Tag | None:
    """Return the content container when a document-level element wins."""
    if el.name == "[document]":
        return el.body if el.body is not None else el
    if el.name == "html":
        return el.body if el.body is not None else el
    return el if el.name == "body" else None


def _records_by_identity(
    candidates: CandidateMapping, index: CandidateIndex | None = None
) -> dict[int, Candidate]:
    if index is not None:
        return dict(index.by_identity)
    return {id(candidate["el"]): candidate for candidate in candidates.values()}


def _extend(
    best_candidate: Candidate,
    candidates: CandidateMapping,
    index: CandidateIndex | None = None,
) -> Tag:
    """Enrich the best candidate with good-ranking siblings."""
    threshold = max(10, best_candidate["score"] * 0.5)
    best = best_candidate["el"]
    wrapper = BeautifulSoup("", "html.parser").new_tag("div")

    container = _container_for_best(best)
    if container is not None:
        siblings = list(container.children)
    else:
        parent = best.parent
        siblings = list(parent.children) if parent is not None else [best]

    selected = []
    by_identity = _records_by_identity(candidates, index)
    for sibling in siblings:
        if isinstance(sibling, (Comment, Doctype, ProcessingInstruction)):
            continue
        if isinstance(sibling, Tag) and sibling.name == "head":
            continue
        if not isinstance(sibling, (Tag, NavigableString)):
            continue

        append = container is not None or sibling is best
        candidate = None
        if isinstance(sibling, Tag):
            candidate = by_identity.get(id(sibling))
            if candidate is None:
                candidate = candidates.get(sibling)
        if candidate is not None and candidate["score"] >= threshold:
            append = True

        if isinstance(sibling, Tag) and sibling.name == "p":
            density = link_density(sibling)
            content = sibling.get_text(strip=True) or ""
            length = len(content)
            if length > 80 and density < 0.25:
                append = True
            elif length < 80 and density == 0 and patterns.punctuation.search(content):
                append = True

        if append:
            selected.append(sibling)

    # Eligibility is complete before extraction mutates any Tag hashes.
    for sibling in selected:
        wrapper.append(sibling)
    return wrapper


def extend(best_candidate: Candidate, candidates: CandidateMapping) -> Tag:
    root = best_candidate["el"]
    while root.parent is not None:
        root = root.parent
    return _extend(best_candidate, candidates, _index_tree(root, candidates))


def _sanitize(
    soup: Tag,
    candidates: CandidateMapping,
    index: CandidateIndex | None,
    add_score: bool = False,
    min_text_length: int = 25,
    length_threshold: int = 25,
) -> Tag:
    """Remove unnecessary markup with low scores."""
    by_identity = _records_by_identity(candidates, index)
    score_snapshot = {
        identity: candidate["score"] for identity, candidate in by_identity.items()
    }

    for header in soup.find_all(patterns.headers):
        if semantic(header) < 0 or link_density(header) > 0.33:
            header.extract()

    allowed: set[int] = set()
    for el in soup.find_all(patterns.text_groups):
        identity = id(el)
        if identity in allowed:
            continue
        weight = semantic(el) + aria(el)
        score = score_snapshot.get(identity, 0)

        if weight + score < 0:
            el.extract()
        elif len(el.get_text(strip=True).split(",")) < 10:
            counts = {kind: len(el.find_all(kind)) for kind in patterns.emphasised}
            counts["li"] -= 100

            length = len(el.get_text(strip=True))
            density = link_density(el)

            strip = False
            if counts["th"]:
                strip = False
            elif counts["p"] and counts["img"] > counts["p"]:
                strip = True
            elif counts["li"] > counts["p"] and el.name not in ("ul", "ol"):
                strip = True
            elif counts["input"] > (counts["p"] / 3):
                strip = True
            elif length < min_text_length and (counts["img"] == 0 or counts["img"] > 2):
                strip = True
            elif weight < 25 and density > 0.5 and length < (2 * length_threshold):
                strip = True
            elif weight >= 25 and density > 0.5:
                strip = True
            elif (counts["embed"] == 1 and length < 75) or counts["embed"] > 1:
                strip = True

            if el.name == "div" and counts["img"] >= 1 and el.find_all("img"):
                strip = False
                allowed.update(id(subelement) for subelement in el.find_all(patterns.text_groups))
            if strip:
                el.extract()

    if add_score:
        _annotate_scores(soup, candidates, index)
    return soup


def sanitize(
    soup: Tag,
    candidates: CandidateMapping,
    add_score: bool = False,
    min_text_length: int = 25,
    length_threshold: int = 25,
) -> Tag:
    return _sanitize(
        soup, candidates, _index_tree(soup, candidates), add_score,
        min_text_length, length_threshold,
    )


def _annotate_scores(
    soup: Tag,
    candidates: CandidateMapping,
    index: CandidateIndex | None,
) -> Tag:
    """Add candidate scores to occurrences identified before mutation."""
    if not candidates:
        return soup
    score_snapshot = {
        identity: candidate["score"]
        for identity, candidate in _records_by_identity(candidates, index).items()
    }
    for el in soup.find_all(True):
        identity = id(el)
        if identity in score_snapshot:
            cast(dict[str, Any], el.attrs)["score"] = (
                score_snapshot[identity] + semantic(el) + aria(el)
            )
    for el in soup.find_all(patterns.text_groups):
        if not el.has_attr("score"):
            cast(dict[str, Any], el.attrs)["score"] = (
                score_snapshot.get(id(el), 0) + semantic(el) + aria(el)
            )
    return soup


def annotate_scores(soup: Tag, candidates: CandidateMapping) -> Tag:
    """Annotate only live occurrences represented by current candidates."""
    if not candidates:
        return soup
    return _annotate_scores(soup, candidates, _index_tree(soup, candidates))


def levenshtein(a: str | bytes, b: str | bytes) -> int:
    """Compute distance with Python 2-like ASCII bytes and safe byte parity."""
    def units(value: str | bytes) -> tuple[str | int, ...]:
        if isinstance(value, bytes):
            return tuple(chr(byte) if byte < 128 else byte for byte in value)
        return tuple(value)

    a_units, b_units = units(a), units(b)
    n, m = len(a_units), len(b_units)
    if n > m:
        a_units, b_units = b_units, a_units
        n, m = m, n

    current = list(range(n + 1))
    for i in range(1, m + 1):
        previous, current = current, [i] + [0] * n
        for j in range(1, n + 1):
            add, delete = previous[j] + 1, current[j - 1] + 1
            change = previous[j - 1]
            if a_units[j - 1] != b_units[i - 1]:
                change += 1
            current[j] = min(add, delete, change)
    return current[n]
