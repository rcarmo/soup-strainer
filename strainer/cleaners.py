#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Markup cleaning functions.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import re
from typing import Any, TypeVar, cast
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import Comment, NavigableString, PageElement, Tag

from . import patterns

HTMLBuffer = TypeVar("HTMLBuffer", str, bytes)


def remove_whitespace(html: HTMLBuffer) -> HTMLBuffer:
    """Remove leading and trailing whitespace from each line in an HTML buffer."""
    separator = "\n" if isinstance(html, str) else b"\n"
    empty = "" if isinstance(html, str) else b""
    return empty.join(line.strip() for line in html.split(separator))


def remove_unlikely(soup: Tag) -> Tag:
    """Remove tags that are unlikely to have anything of interest."""
    for element in soup.find_all():
        identifier = ""
        if "class" in element.attrs:
            classes = element.get("class")
            if isinstance(classes, str):
                identifier += classes
            elif classes is not None:
                identifier += "".join(str(item) for item in classes)
        if "id" in element.attrs:
            identifier += str(element["id"])
        if (
            patterns.unlikely.search(identifier)
            and not patterns.low_potential.search(identifier)
            and element.name != "body"
        ):
            element.extract()
    return soup


def demote_divs(soup: Tag) -> Tag:
    """Demote divs only when all descendant elements fit inside a paragraph."""
    for element in soup.find_all("div"):
        if all(child.name in patterns.phrasing_tags for child in element.find_all()):
            element.name = "p"
    return soup


def remove_breaks(html: HTMLBuffer) -> HTMLBuffer:
    """Remove adjacent BR tags and replace them with closing and opening Ps."""
    if isinstance(html, bytes):
        breaks = re.compile(
            patterns.breaks.pattern.encode("ascii"), re.IGNORECASE | re.ASCII
        )
        return breaks.sub(b"</p><p>", html)
    return patterns.breaks.sub("</p><p>", html)


ASCII_WHITESPACE = " \t\n\f\r"
PARAGRAPH_CONTAINERS = {
    "address", "article", "aside", "blockquote", "body", "details", "dialog",
    "dd", "div", "dt", "fieldset", "figcaption", "figure", "footer", "form",
    "header", "hgroup", "html", "li", "main", "nav", "section", "[document]",
}
PHRASING_CONTEXTS = patterns.phrasing_tags | {"textarea", "pre"}


def _break_run(children: list[PageElement], start: int) -> int | None:
    """Return the end of a run of BR siblings separated by ASCII whitespace."""
    first = children[start]
    if not isinstance(first, Tag):
        return None
    if first.name != "br":
        return None
    breaks = 1
    index = start + 1
    while index < len(children):
        child = children[index]
        if isinstance(child, NavigableString) and not isinstance(child, Tag):
            if str(child).strip(ASCII_WHITESPACE):
                break
        elif isinstance(child, Tag) and child.name == "br":
            breaks += 1
        else:
            break
        index += 1
    return index if breaks >= 2 else None


def _new_paragraph() -> Tag:
    return BeautifulSoup("", "html.parser").new_tag("p")


def _append_chunk(parent: Tag, chunk: list[PageElement]) -> None:
    """Append one split chunk, wrapping phrasing runs in valid paragraphs."""
    phrasing: list[PageElement] = []

    def flush() -> None:
        if not any(
            not isinstance(node, str) or node.strip(ASCII_WHITESPACE)
            for node in phrasing
        ):
            phrasing.clear()
            return
        paragraph = _new_paragraph()
        for node in phrasing:
            paragraph.append(node)
        parent.append(paragraph)
        phrasing.clear()

    for child in chunk:
        if isinstance(child, Tag) and child.name not in patterns.phrasing_tags:
            flush()
            parent.append(child)
        else:
            phrasing.append(child)
    flush()


def _split_breaks(parent: Tag) -> None:
    children = list(parent.children)
    chunks: list[list[PageElement]] = [[]]
    changed = False
    index = 0
    while index < len(children):
        end = _break_run(children, index)
        if end is None:
            chunks[-1].append(children[index])
            index += 1
        else:
            changed = True
            chunks.append([])
            index = end
    if not changed:
        return

    for child in children:
        child.extract()
    if parent.name == "p":
        wrappers = [parent]
        anchor: Tag = parent
        for _ in chunks[1:]:
            paragraph = _new_paragraph()
            anchor.insert_after(paragraph)
            wrappers.append(paragraph)
            anchor = paragraph
        for wrapper, chunk in zip(wrappers, chunks):
            for child in chunk:
                wrapper.append(child)
        return
    for chunk in chunks:
        _append_chunk(parent, chunk)


def convert_breaks(soup: Tag) -> Tag:
    """Split direct BR runs using an iterative, context-aware traversal."""
    pending: list[tuple[Tag, bool]] = [(soup, False)]
    while pending:
        parent, inherited_block = pending.pop()
        blocked = inherited_block or parent.name in PHRASING_CONTEXTS
        if not blocked and (parent.name in PARAGRAPH_CONTAINERS or parent.name == "p"):
            _split_breaks(parent)
        children = [child for child in parent.children if isinstance(child, Tag)]
        pending.extend((child, blocked) for child in reversed(children))
    return soup


def cleanup(soup: Tag) -> Tag:
    """Remove unwanted tags and attributes."""
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    for tag_name in patterns.strip_tags:
        for element in soup.find_all(tag_name):
            element.extract()

    for tag_name in patterns.sanitizable_tags:
        for element in soup.find_all(tag_name):
            attrs = list(element.attrs)
            for attribute in attrs:
                if any(pattern.search(attribute) for pattern in patterns.strip_attrs):
                    del element[attribute]
            if "class" in attrs:
                classes = element.get("class")
                class_values = (
                    [classes] if isinstance(classes, str)
                    else list(classes) if classes is not None
                    else []
                )
                new_classes = [
                    str(class_name)
                    for class_name in class_values
                    if not any(
                        pattern.search(str(class_name))
                        for pattern in patterns.strip_classes
                    )
                ]
                if new_classes:
                    cast(dict[str, Any], element.attrs)["class"] = new_classes
                else:
                    del element["class"]
    return soup


def make_links_absolute(soup: Tag, url: str | bytes) -> None:
    """Prepend a base URL to all hrefs, accepting an ASCII bytes URL."""
    base_url = url.decode("ascii") if isinstance(url, bytes) else url
    for element in soup.find_all("a", href=True):
        href = element["href"]
        if isinstance(href, bytes):
            href_text = href.decode("ascii")
        elif isinstance(href, str):
            href_text = href
        else:
            href_text = str(href)
        element["href"] = urljoin(base_url, href_text)


def set_encoding(soup: Tag) -> Tag:
    """Return *soup* unchanged for compatibility with the original helper."""
    return soup
