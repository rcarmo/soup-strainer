#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extract an article from a local HTML file or URL.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import argparse
import codecs
import importlib
import pathlib
import sys
from typing import Protocol, cast
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from http.client import HTTPException

from bs4 import FeatureNotFound

from strainer import Strainer

class _CodecInfo(Protocol):
    def decode(self, payload: bytes, errors: str = ...) -> tuple[str, int]: ...


class _Encoding(Protocol):
    codec_info: _CodecInfo


class _Webencodings(Protocol):
    def lookup(self, label: str) -> _Encoding | None: ...


webencodings = cast(_Webencodings, importlib.import_module("webencodings"))
TIMEOUT = 30
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)


def _decode_transport(payload: bytes, charset: str | None) -> str | bytes:
    """Apply an HTTP charset unless a byte-order mark already defines one."""
    if payload.startswith(
        (codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE,
         codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF8)
    ):
        return payload
    if charset is None:
        return payload
    encoding = webencodings.lookup(charset)
    if encoding is None:
        return payload
    decoded, _ = encoding.codec_info.decode(payload, "replace")
    return decoded


def fetch(source: str) -> str | bytes:
    """Read a URL or local file, respecting a recognised HTTP charset."""
    parsed = urlparse(source)
    if parsed.scheme in ("http", "https"):
        request = Request(source, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=TIMEOUT) as response:
            payload = response.read()
            charset = response.headers.get_content_charset()
        return _decode_transport(payload, charset)
    return pathlib.Path(source).read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="URL or path to an HTML file")
    parser.add_argument(
        "--parser",
        choices=("html5lib", "lxml", "html.parser"),
        default="html5lib",
    )
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()

    try:
        result = Strainer(prettify=True, parser=args.parser).feed(fetch(args.source))
        if args.output:
            args.output.write_text(result, encoding="utf-8")
        else:
            print(result)
    except (OSError, ValueError, UnicodeError, FeatureNotFound, HTTPException) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
