# -*- coding: utf-8 -*-
"""Generate normalized Python 2 goldens for the checked-in function tests.

Run from the Python 3 checkout after deleting reference *.pyc files:
  find /home/agent/soup-strainer-py2 -name '*.pyc' -delete
  /tmp/py27/bin/python tests/generate_py2_goldens.py

Only the read-only Python 2 reference package is imported.  Its vendored bs4 and
html5lib are therefore used for every value printed here.
"""
from __future__ import print_function

import os
import sys
from pprint import pprint

REFERENCE = "/home/agent/soup-strainer-py2"
sys.path.insert(0, os.path.join(REFERENCE, "strainer"))
sys.path.insert(0, REFERENCE)

from bs4 import BeautifulSoup
import cleaners
import scorers


def parser(html):
    return BeautifulSoup(html, "html5lib")


def text_and_tags(soup):
    return {
        "tags": [el.name for el in soup.find_all()],
        "text": soup.get_text("|", strip=True),
    }


def candidate_summary(html):
    soup = parser(html)
    candidates = scorers.text_blocks(soup, 25)
    values = []
    for el in soup.find_all(["a", "div", "li", "ol", "p"]):
        if el in candidates:
            values.append((el.name, el.get("id"), round(candidates[el]["score"], 3)))
    winner = scorers.highest(candidates)
    return values, None if winner is None else (winner["el"].name, winner["el"].get("id"), round(winner["score"], 3))


whitespace_html = "  <div>\n    Hello   world \n  <p> Again </p>\n</div> "
print("remove_whitespace:"); pprint(cleaners.remove_whitespace(whitespace_html))

breaks_html = '<div class="content">First line.<br><br>Second line.<br /> \n <BR>Third line.</div>'
print("remove_breaks:"); pprint(cleaners.remove_breaks(breaks_html))

unlikely_soup = parser('<main><nav id="site-nav">Navigation</nav><div class="sidebar">Side</div><article class="main-column"><p>Useful article text.</p></article><div class="article-extra">Extra</div></main>')
print("remove_unlikely:"); pprint(text_and_tags(cleaners.remove_unlikely(unlikely_soup)))

demote_soup = parser('<main><div id="plain">Only prose.</div><div id="nested"><span>still prose</span></div><div id="blocks"><p>A paragraph.</p><ul><li>one</li></ul></div></main>')
cleaners.demote_divs(demote_soup)
print("demote_divs:"); pprint([(el.get("id"), el.name) for el in demote_soup.find_all(id=True)])

cleanup_soup = parser('<!-- hidden --><div width="300" data-keep="yes" style="color:red" class="MsoNormal good"><p onclick="bad()" rel="next">Text <em>emphasis</em></p><script>alert(1)</script><iframe src="x"></iframe></div>')
cleaned = cleaners.cleanup(cleanup_soup)
print("cleanup:"); pprint({
    "tags": [el.name for el in cleaned.find_all()],
    "attrs": [(el.name, sorted(el.attrs.items())) for el in cleaned.find_all()],
    "text": cleaned.get_text("|", strip=True),
})

link_soup = parser('<div id="mixed">Alpha <a>beta gamma</a> delta <a>epsilon</a>.</div><p id="empty"></p>')
print("link_density:"); pprint((
    scorers.link_density(link_soup.find(id="mixed")),
    scorers.link_density(link_soup.find(id="empty")),
))

weight_soup = parser('''<div id="positive" class="article shadow" aria-relevant="additions"></div>
<div id="negative" class="sidebar social" aria-hidden="true" aria-controls="x"></div>
<strong id="formatting" class="body"></strong>''')
print("weights:"); pprint([(el.get("id"), scorers.semantic(el), scorers.aria(el), scorers.singleton(el)) for el in weight_soup.find_all(id=True)])

candidates_html = '''<html><body>
<section id="section"><div id="parent" class="article-body"><p id="first">A carefully written opening paragraph contains enough words, punctuation, and detail to cross the threshold.</p><p id="second">A second paragraph adds related context, examples, and another comma, while remaining part of the same article.</p></div></section>
<aside id="aside"><p id="short">Short.</p><p id="links"><a>alpha</a> <a>beta</a> <a>gamma</a> <a>delta</a></p></aside>
</body></html>'''
print("text_blocks/highest:"); pprint(candidate_summary(candidates_html))
