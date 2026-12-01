#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Markup cleaning functions.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import re
from typing import TypeVar
from urllib.parse import urljoin

from bs4.element import Comment, Tag

from . import patterns

HTMLBuffer = TypeVar("HTMLBuffer", str, bytes)


def remove_whitespace(html: HTMLBuffer) -> HTMLBuffer:
    """Remove leading and trailing whitespace from each line in an HTML buffer."""
    separator = "\n" if isinstance(html, str) else b"\n"
    empty = "" if isinstance(html, str) else b""
    return empty.join(line.strip() for line in html.split(separator))  # type: ignore[return-value]


def remove_unlikely(soup: Tag) -> Tag:
    """Remove tags that are unlikely to have anything of interest."""
    for element in soup.find_all():
        identifier = ""
        if "class" in element.attrs:
            identifier += "".join(element.get("class", []))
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
    """Demote divs that do not contain other block elements."""
    for element in soup.find_all("div"):
        child_names = "".join(child.name for child in element.find_all())
        if not patterns.significant_children.search(child_names):
            element.name = "p"
    return soup


def remove_breaks(html: HTMLBuffer) -> HTMLBuffer:
    """Remove adjacent BR tags and replace them with closing and opening Ps."""
    if isinstance(html, bytes):
        breaks = re.compile(
            patterns.breaks.pattern.encode("ascii"), re.IGNORECASE | re.ASCII
        )
        return breaks.sub(b"</p><p>", html)  # type: ignore[return-value]
    return patterns.breaks.sub("</p><p>", html)  # type: ignore[return-value]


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
                new_classes = [
                    class_name
                    for class_name in element.get("class", [])
                    if not any(pattern.search(class_name) for pattern in patterns.strip_classes)
                ]
                if new_classes:
                    element["class"] = new_classes
                else:
                    del element["class"]
    return soup


def make_links_absolute(soup: Tag, url: str | bytes) -> None:
    """Prepend a base URL to all hrefs, accepting an ASCII bytes URL."""
    base_url = url.decode("ascii") if isinstance(url, bytes) else url
    for element in soup.find_all("a", href=True):
        href = element["href"]
        if isinstance(href, bytes):
            href = href.decode("ascii")
        element["href"] = urljoin(base_url, href)


def set_encoding(soup: Tag) -> Tag:
    """Return *soup* unchanged for compatibility with the original helper."""
    return soup
