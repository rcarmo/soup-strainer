#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extract an article from a local HTML file or URL.

Created by: Rui Carmo
License: MIT (see LICENSE for details)
"""

import argparse
import pathlib
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from strainer import Strainer

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)


def fetch(source: str) -> bytes:
    """Read HTML from a URL or a local file."""
    parsed = urlparse(source)
    if parsed.scheme in ("http", "https"):
        request = Request(source, headers={"User-Agent": USER_AGENT})
        with urlopen(request) as response:
            return response.read()
    return pathlib.Path(source).read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="URL or path to an HTML file")
    parser.add_argument(
        "--parser",
        choices=("html5lib", "lxml", "html.parser"),
        default="html5lib",
    )
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()

    result = Strainer(prettify=True, parser=args.parser).feed(fetch(args.source))
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
