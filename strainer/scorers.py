#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Markup scoring functions.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

from bs4 import BeautifulSoup
from bs4.element import Comment, Doctype, NavigableString, ProcessingInstruction, Tag

from . import patterns

# scores for individual tags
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
        for class_name in el.get("class", []):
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


def text_blocks(soup: Tag, min_text_length: int = 25) -> dict:
    """Score document text blocks, preserving Python 2 arithmetic and keys."""
    candidates = {}
    by_identity = {}

    def candidate(el: Tag) -> dict:
        key = id(el)
        if key not in by_identity:
            # Python 2 aggregated structurally equal Tags. Hash each distinct
            # object once, then memoise that historical record by identity.
            record = candidates.get(el)
            if record is None:
                record = {"score": singleton(el), "el": el}
                candidates[el] = record
            by_identity[key] = record
        return by_identity[key]

    for el in soup.find_all(patterns.text_blocks):
        parent = el.parent
        grandparent = parent.parent if parent is not None else None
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

    return candidates


def highest(candidates: dict) -> dict | None:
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


def extend(best_candidate: dict, candidates: dict) -> Tag:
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
    for sibling in siblings:
        if isinstance(sibling, (Comment, Doctype, ProcessingInstruction)):
            continue
        if isinstance(sibling, Tag) and sibling.name == "head":
            continue
        if not isinstance(sibling, (Tag, NavigableString)):
            continue

        append = container is not None or sibling is best
        candidate = candidates.get(sibling) if isinstance(sibling, Tag) else None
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


def sanitize(
    soup: Tag,
    candidates: dict,
    add_score: bool = False,
    min_text_length: int = 25,
    length_threshold: int = 25,
) -> Tag:
    """Remove unnecessary markup with low scores."""
    by_identity = {id(candidate["el"]): candidate for candidate in candidates.values()}
    score_snapshot = {
        identity: candidate["score"] for identity, candidate in by_identity.items()
    }

    for header in soup.find_all(patterns.headers):
        if semantic(header) < 0 or link_density(header) > 0.33:
            header.extract()

    allowed = set()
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
        annotate_scores(soup, candidates)
    return soup


def annotate_scores(soup: Tag, candidates: dict) -> Tag:
    """Add candidate scores after extraction and retry decisions are complete."""
    score_snapshot = {
        id(candidate["el"]): candidate["score"] for candidate in candidates.values()
    }
    for el in soup.find_all(True):
        identity = id(el)
        if identity in score_snapshot:
            el["score"] = score_snapshot[identity] + semantic(el) + aria(el)
    for el in soup.find_all(patterns.text_groups):
        if not el.has_attr("score"):
            el["score"] = score_snapshot.get(id(el), 0) + semantic(el) + aria(el)
    return soup


def levenshtein(a: str | bytes, b: str | bytes) -> int:
    """Compute distance with Python 2-like ASCII bytes and safe byte parity."""
    def units(value: str | bytes) -> tuple:
        if isinstance(value, bytes):
            return tuple(chr(byte) if byte < 128 else byte for byte in value)
        return tuple(value)

    a, b = units(a), units(b)
    n, m = len(a), len(b)
    if n > m:
        a, b = b, a
        n, m = m, n

    current = list(range(n + 1))
    for i in range(1, m + 1):
        previous, current = current, [i] + [0] * n
        for j in range(1, n + 1):
            add, delete = previous[j] + 1, current[j - 1] + 1
            change = previous[j - 1]
            if a[j - 1] != b[i - 1]:
                change += 1
            current[j] = min(add, delete, change)
    return current[n]
