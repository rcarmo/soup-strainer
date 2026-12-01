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
        try:
            utf8 = buffer.decode("utf-8")
        except UnicodeDecodeError:
            utf8 = None
        if any(marker in buffer for marker in (b"\x1b$@", b"\x1b$B", b"\x1b$(D")):
            try:
                return buffer.decode("iso-2022-jp")
            except UnicodeDecodeError:
                pass
        return utf8 if utf8 is not None else buffer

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
    def _wrap_body(soup: Tag) -> Tag:
        wrapper = BeautifulSoup("", "html.parser").new_tag("div")
        container = soup.body if soup.body is not None else soup
        for child in list(container.children):
            wrapper.append(child)
        return wrapper

    @staticmethod
    def _format(soup: Tag, prettify: bool) -> Tag | str:
        if not prettify:
            return soup
        try:
            return soup.prettify()
        except RecursionError:
            return Strainer._prettify_iterative(soup)

    @staticmethod
    def _prettify_iterative(soup: Tag) -> str:
        import html

        void = {
            "area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr",
        }
        lines: list[str] = []
        pending: list[tuple[object, int, bool]] = [(soup, 0, False)]
        while pending:
            node, depth, closing = pending.pop()
            if isinstance(node, Tag):
                indent = "  " * depth
                if closing:
                    lines.append(f"{indent}</{node.name}>\n")
                    continue
                attrs = []
                for name, value in node.attrs.items():
                    rendered = (
                        " ".join(str(item) for item in value)
                        if isinstance(value, list)
                        else str(value)
                    )
                    attrs.append(f' {name}="{html.escape(rendered, quote=True)}"')
                lines.append(f"{indent}<{node.name}{''.join(attrs)}>\n")
                if node.name not in void:
                    pending.append((node, depth, True))
                    pending.extend(
                        (child, depth + 1, False)
                        for child in reversed(list(node.children))
                    )
            else:
                text = str(node)
                if text.strip():
                    lines.append(f"{'  ' * depth}{html.escape(text)}\n")
        return "".join(lines)

    @staticmethod
    def _markup_length(soup: Tag) -> int:
        try:
            return len(str(soup))
        except RecursionError:
            total = 0
            pending: list[object] = [soup]
            while pending:
                node = pending.pop()
                if isinstance(node, Tag):
                    total += len(node.name or "") + 5
                    pending.extend(reversed(list(node.children)))
                else:
                    total += len(str(node))
            return total

    @staticmethod
    def _has_usable_content(soup: Tag) -> bool:
        return bool(
            soup.get_text(strip=True)
            or soup.find(["audio", "canvas", "img", "svg", "video"])
        )

    def _fallback(self, buffer: str | bytes) -> Tag:
        parsed = cleaners.convert_breaks(self._parse(buffer))
        fallback = cleaners.cleanup(parsed)
        return self._wrap_body(fallback)

    def feed(self, buffer: str | bytes) -> Tag | str:
        """Extract HTML; BOM-less UTF-16/32 and non-UTF8 parser defaults vary."""
        original = self._decode_buffer(buffer)
        aggressive = True
        while True:
            parsed: Tag = cleaners.convert_breaks(self._parse(original))
            cleaned: Tag = cleaners.cleanup(parsed)
            soup = cleaners.set_encoding(cleaned)
            if aggressive:
                soup = cleaners.remove_unlikely(soup)
            soup = cleaners.demote_divs(soup)
            candidates, candidate_index = scorers._text_blocks(
                soup, self.block_threshold
            )
            if log.isEnabledFor(logging.DEBUG):
                for candidate in candidates.values():
                    log.debug(
                        ">>> %f: %s",
                        candidate["score"],
                        str(candidate["el"])[:80].replace("\n", " "),
                    )

            best_candidate = scorers.highest(candidates)
            if best_candidate:
                result = scorers._extend(best_candidate, candidates, candidate_index)
            elif aggressive:
                aggressive = False
                continue
            else:
                clean = self._fallback(original)
                return self._format(clean, self.prettify)

            clean = scorers._sanitize(
                result, candidates, candidate_index, add_score=False
            )
            if aggressive and (
                self._markup_length(clean) < self.article_threshold
                or not self._has_usable_content(clean)
            ):
                aggressive = False
                continue

            if not self._has_usable_content(clean):
                clean = self._fallback(original)

            if self.add_score:
                scorers._annotate_scores(clean, candidates, candidate_index)
            return self._format(clean, self.prettify)
