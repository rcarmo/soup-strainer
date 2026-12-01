import inspect

from bs4 import BeautifulSoup

from strainer import cleaners


def normalise(soup):
    return {
        "tags": [tag.name for tag in soup.find_all()],
        "text": soup.get_text("|", strip=True),
    }


def test_remove_whitespace_golden():
    # Frozen from the same call under /tmp/py27 and the read-only Python 2
    # reference using its vendored bs4/html5lib (tests/generate_py2_goldens.py).
    html = "  <div>\n    Hello   world \n  <p> Again </p>\n</div> "
    assert cleaners.remove_whitespace(html) == (
        "<div>Hello   world<p> Again </p></div>"
    )


def test_remove_breaks_uses_substitution_result():
    # Python 2 golden from tests/generate_py2_goldens.py.  This also guards the
    # regression where remove_breaks discarded the re.sub result and returned
    # None.
    html = '<div class="content">First line.<br><br>Second line.<br /> \n <BR>Third line.</div>'
    assert cleaners.remove_breaks(html) == (
        '<div class="content">First line.</p><p>Second line.</p><p>Third line.</div>'
    )


def test_remove_unlikely_golden():
    # Python 2 golden, compared structurally because serialisation differs in
    # modern BeautifulSoup.
    soup = BeautifulSoup(
        '<main><nav id="site-nav">Navigation</nav><div class="sidebar">Side</div>'
        '<article class="main-column"><p>Useful article text.</p></article>'
        '<div class="article-extra">Extra</div></main>',
        "html5lib",
    )

    assert normalise(cleaners.remove_unlikely(soup)) == {
        "tags": ["html", "head", "body", "main", "article", "p"],
        "text": "Useful article text.",
    }


def test_demote_divs_only_when_descendants_are_phrasing_content():
    soup = BeautifulSoup(
        '<main><div id="plain">Only prose.</div>'
        '<div id="nested"><span>still prose</span></div>'
        '<div id="blocks"><p>A paragraph.</p><ul><li>one</li></ul></div></main>',
        "html5lib",
    )

    cleaners.demote_divs(soup)
    assert [(el["id"], el.name) for el in soup.find_all(id=True)] == [
        ("plain", "p"),
        ("nested", "p"),
        ("blocks", "div"),
    ]


def test_cleanup_preserves_table_attributes_and_removes_event_handlers():
    soup = BeautifulSoup(
        '<table><tr><th colspan="2" scope="col">Heading</th>'
        '<td rowspan="3" onclick="bad()" onmouseover="bad()">Cell</td></tr></table>',
        "html.parser",
    )

    cleaned = cleaners.cleanup(soup)

    assert cleaned.th["colspan"] == "2"
    assert cleaned.th["scope"] == "col"
    assert cleaned.td["rowspan"] == "3"
    assert not cleaned.td.has_attr("onclick")
    assert not cleaned.td.has_attr("onmouseover")


def test_demote_divs_checks_exact_descendant_names_and_blocks_invalid_p_content():
    soup = BeautifulSoup(
        '<div id="phrasing"><span>safe</span><strong>bold</strong></div>'
        '<div id="heading"><h2>Heading</h2></div>'
        '<div id="section"><section>Section</section></div>',
        "html.parser",
    )

    cleaners.demote_divs(soup)

    assert soup.find(id="phrasing").name == "p"
    assert soup.find(id="heading").name == "div"
    assert soup.find(id="section").name == "div"


def test_convert_breaks_only_changes_real_br_siblings():
    soup = BeautifulSoup(
        '<div id="article" title="literal <br><br>">one<br><br>two'
        '<textarea>literal <br><br> text</textarea></div>',
        "html.parser",
    )

    cleaners.convert_breaks(soup)

    assert soup.find(id="article")["title"] == "literal <br><br>"
    assert soup.textarea.string == "literal <br><br> text"
    assert [p.get_text(strip=True) for p in soup.find_all("p")] == [
        "one",
        "twoliteral <br><br> text",
    ]
    assert soup.find("br") is None


def test_convert_breaks_treats_nbsp_as_content_not_separator_whitespace():
    soup = BeautifulSoup(
        "<p>First line<br>&nbsp;<br>Second line has meaningful NBSP text.</p>",
        "html.parser",
    )

    cleaners.convert_breaks(soup)

    assert len(soup.find_all("p")) == 1
    assert len(soup.find_all("br")) == 2
    assert "\u00a0" in soup.p.get_text()

    split_soup = BeautifulSoup(
        "<div>First<br><br>&nbsp;<br><br>Last</div>", "html.parser"
    )
    cleaners.convert_breaks(split_soup)
    assert [p.get_text() for p in split_soup.find_all("p")] == [
        "First",
        "\u00a0",
        "Last",
    ]


def test_convert_breaks_does_not_split_inside_phrasing_or_preformatted_elements():
    soup = BeautifulSoup(
        "<p>Start <em>Some title<br><br>continued title</em> end.</p>"
        "<pre>alpha<br><br>beta</pre>",
        "html.parser",
    )

    cleaners.convert_breaks(soup)

    assert str(soup.p) == (
        "<p>Start <em>Some title<br/><br/>continued title</em> end.</p>"
    )
    assert len(soup.find_all("p")) == 1
    assert str(soup.pre) == "<pre>alpha<br/><br/>beta</pre>"


def test_convert_breaks_visits_descendants_after_parent_conversion():
    soup = BeautifulSoup(
        "<div>outer first<br><br>"
        "<div>inner first<br><br>inner second</div></div>",
        "html.parser",
    )

    cleaners.convert_breaks(soup)

    outer = soup.div
    assert [p.get_text(strip=True) for p in outer.find_all("p", recursive=False)] == [
        "outer first"
    ]
    inner = outer.find("div")
    assert [p.get_text(strip=True) for p in inner.find_all("p", recursive=False)] == [
        "inner first",
        "inner second",
    ]
    assert soup.find("br") is None


def test_helper_parameter_names_preserve_public_keywords():
    assert list(inspect.signature(cleaners.remove_whitespace).parameters) == ["html"]
    assert list(inspect.signature(cleaners.remove_unlikely).parameters) == ["soup"]
    assert list(inspect.signature(cleaners.demote_divs).parameters) == ["soup"]
    assert list(inspect.signature(cleaners.remove_breaks).parameters) == ["html"]
    assert list(inspect.signature(cleaners.cleanup).parameters) == ["soup"]
    assert list(inspect.signature(cleaners.make_links_absolute).parameters) == [
        "soup",
        "url",
    ]
    assert list(inspect.signature(cleaners.set_encoding).parameters) == ["soup"]


def test_make_links_absolute_accepts_ascii_bytes_url():
    soup = BeautifulSoup('<a href="/article/1">Story</a>', "html.parser")

    assert cleaners.make_links_absolute(
        soup=soup, url=b"https://example.test/archive/page.html"
    ) is None
    assert soup.a["href"] == "https://example.test/article/1"


def test_cleanup_preserves_non_ascii_lookalike_of_mso_class():
    soup = BeautifulSoup(
        '<div class="MſoNormal good">kept</div>', "html.parser"
    )

    cleaned = cleaners.cleanup(soup)

    assert cleaned.div["class"] == ["MſoNormal", "good"]


def test_remove_breaks_does_not_treat_non_ascii_space_as_whitespace():
    # Python 2's byte regex did not match NBSP between BR tags.  re.ASCII keeps
    # this behaviour in Python 3 instead of using Unicode \s semantics.
    html = "<br>\u00a0<br>"

    assert cleaners.remove_breaks(html) == html


def test_set_encoding_is_compatibility_noop():
    soup = BeautifulSoup("<p>Não altere este texto.</p>", "html.parser")

    result = cleaners.set_encoding(soup=soup)

    assert result is soup
    assert soup.get_text() == "Não altere este texto."


def test_class_and_id_regexes_are_ascii_case_insensitive_only():
    positive = BeautifulSoup('<div class="artİcle"></div>', "html.parser").div
    negative = BeautifulSoup('<div id="sİdebar"></div>', "html.parser").div

    # Python 3 Unicode IGNORECASE treats dotted-I as I.  Python 2's byte
    # patterns did not, and the port deliberately compiles these with re.ASCII.
    assert cleaners.patterns.positive.search("artİcle") is None
    assert cleaners.patterns.negative.search("sİdebar") is None
    assert scorers_semantic(positive) == 0
    assert scorers_semantic(negative) == 0


def scorers_semantic(el):
    # Imported lazily to keep the cleaner tests' dependency declaration clear.
    from strainer import scorers

    return scorers.semantic(el=el)


def test_cleanup_golden():
    # Python 2 golden, with attribute and tag order normalised rather than
    # comparing markup spelling from two very different BeautifulSoup releases.
    soup = BeautifulSoup(
        '<!-- hidden --><div width="300" data-keep="yes" style="color:red" '
        'class="MsoNormal good"><p onclick="bad()" rel="next">Text '
        '<em>emphasis</em></p><script>alert(1)</script><iframe src="x"></iframe></div>',
        "html5lib",
    )

    cleaned = cleaners.cleanup(soup)
    assert normalise(cleaned) == {
        "tags": ["html", "body", "div", "p", "em"],
        "text": "Text|emphasis",
    }
    assert [(el.name, dict(el.attrs)) for el in cleaned.find_all()] == [
        ("html", {}),
        ("body", {}),
        ("div", {"class": ["good"], "data-keep": "yes"}),
        ("p", {}),
        ("em", {}),
    ]
