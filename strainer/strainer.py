#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Main class.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import codecs
import logging

from bs4 import BeautifulSoup
from bs4.element import Tag

from . import cleaners, scorers

log = logging.getLogger(__name__)


class Strainer:
    def __init__(
        self,
        prettify: bool = False,
        add_score: bool = False,
        block_threshold: int = 25,
        article_threshold: int = 250,
        parser: str = "html5lib",
    ) -> None:
        """Set extraction defaults."""
        if parser not in ("html5lib", "lxml", "html.parser"):
            raise ValueError(
                f"parser must be one of 'html5lib', 'lxml', or 'html.parser'; got {parser!r}"
            )
        self.parser = parser
        self.add_score = add_score
        self.block_threshold = block_threshold
        self.article_threshold = article_threshold
        self.prettify = prettify

    @staticmethod
    def _decode_buffer(buffer: str | bytes) -> str | bytes:
        """Decode BOM and UTF-8 bytes; preserve legacy bytes for BeautifulSoup.

        BOM-less UTF-16 and UTF-32 are unsupported; pass text or include a BOM.
        """
        if isinstance(buffer, str):
            return buffer
        if buffer.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            return buffer.decode("utf-32", errors="replace")
        if buffer.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return buffer.decode("utf-16", errors="replace")
        if buffer.startswith(codecs.BOM_UTF8):
            return buffer.decode("utf-8-sig", errors="replace")
        if any(marker in buffer for marker in (b"\x1b$@", b"\x1b$B", b"\x1b$(D")):
            try:
                return buffer.decode("iso-2022-jp")
            except UnicodeDecodeError:
                pass
        try:
            return buffer.decode("utf-8")
        except UnicodeDecodeError:
            return buffer

    def _parse(self, buffer: str | bytes) -> BeautifulSoup:
        """Parse text or let BeautifulSoup decode non-UTF-8 legacy bytes."""
        soup = BeautifulSoup(buffer, self.parser)

        # lxml places fragment content following a bare meta element inside
        # <head>. Move non-metadata content into a body before cleanup.
        if self.parser == "lxml" and soup.html and soup.head and soup.body is None:
            body = soup.new_tag("body")
            for child in list(soup.head.children):
                if getattr(child, "name", None) not in (
                    "base",
                    "link",
                    "meta",
                    "noscript",
                    "style",
                    "title",
                ):
                    body.append(child)
            soup.html.append(body)
        return soup

    @staticmethod
    def _wrap_body(soup: BeautifulSoup) -> Tag:
        wrapper = soup.new_tag("div")
        container = soup.body if soup.body is not None else soup
        for child in list(container.children):
            wrapper.append(child)
        return wrapper

    @staticmethod
    def _has_usable_content(soup: Tag) -> bool:
        return bool(
            soup.get_text(strip=True)
            or soup.find(["audio", "canvas", "img", "svg", "video"])
        )

    def _fallback(self, buffer: str | bytes) -> Tag:
        fallback = cleaners.cleanup(self._parse(buffer))
        return self._wrap_body(fallback)

    def feed(self, buffer: str | bytes) -> Tag | str:
        """Extract HTML; BOM-less UTF-16/32 and non-UTF8 parser defaults vary."""
        original = self._decode_buffer(buffer)
        cleaned = cleaners.cleanup(
            self._parse(cleaners.remove_breaks(cleaners.remove_whitespace(original)))
        )
        source = str(cleaners.set_encoding(cleaned))

        aggressive = True
        while True:
            soup = self._parse(source)
            if aggressive:
                soup = cleaners.remove_unlikely(soup)
            soup = cleaners.demote_divs(soup)
            candidates = scorers.text_blocks(soup, self.block_threshold)
            for candidate in candidates.values():
                log.debug(
                    ">>> %f: %s",
                    candidate["score"],
                    str(candidate["el"])[:80].replace("\n", " "),
                )

            best_candidate = scorers.highest(candidates)
            if best_candidate:
                result = scorers.extend(best_candidate, candidates)
            elif aggressive:
                aggressive = False
                continue
            else:
                clean = self._fallback(original)
                return clean.prettify() if self.prettify else clean

            clean = scorers.sanitize(result, candidates, add_score=False)
            if aggressive and (
                len(str(clean)) < self.article_threshold
                or not self._has_usable_content(clean)
            ):
                aggressive = False
                continue

            if not self._has_usable_content(clean):
                clean = self._fallback(original)

            if self.add_score:
                scorers.annotate_scores(clean, candidates)
            return clean.prettify() if self.prettify else clean
