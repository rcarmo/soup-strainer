import importlib.util
from pathlib import Path

import pytest
from bs4.element import Tag

from strainer import Strainer


FIXTURES = Path(__file__).parent / "fixtures"


def normalized_text(tag):
    return " ".join(tag.get_text(" ", strip=True).split())


def test_feed_extracts_blog_article_as_tag_in_reading_order(fixture_text):
    result = Strainer().feed(fixture_text("blog_article.html"))

    assert isinstance(result, Tag)
    assert result.name == "div"
    paragraphs = [
        "A useful field notebook does more than hold observations",
        "Start with a repeatable heading",
        "Sketches are helpful, but simple labels turn them into evidence",
        "At the end of each visit, write one short conclusion",
    ]
    text = normalized_text(result)
    positions = [text.index(paragraph) for paragraph in paragraphs]
    assert positions == sorted(positions)
    for unwanted in (
        "Home Archive About",
        "Related field guides",
        "Reader comments",
        "Wonderful guide, I tried the checklist today",
        "Copyright Field Journal",
        "Tweet this field note",
    ):
        assert unwanted not in text


def test_br_breaks_become_paragraphs_without_break_runs(fixture_text):
    result = Strainer().feed(fixture_text("breaks_article.html"))

    assert isinstance(result, Tag)
    assert result.name == "div"
    assert len(result.find_all("p")) >= 2
    assert result.find("br") is None
    text = normalized_text(result)
    assert "Morning light reached the oldest part of the orchard" in text
    assert "Near the stone wall, a robin worked" in text
    assert "By noon, the notebook held three pages" in text
    assert "Community orchard newsletter" not in text
    assert "News Topics" not in text


def test_related_link_heavy_blocks_do_not_displace_article(fixture_text):
    result = Strainer().feed(fixture_text("related_links.html"))
    text = normalized_text(result)

    assert "Volunteers began the restoration" in text
    assert "Over two summers, students measured water clarity" in text
    assert "The final phase added a public path" in text
    for unwanted in (
        "More environment stories",
        "How a river recovered",
        "You may like this",
        "Another recommendation",
    ):
        assert unwanted not in text


def test_non_ascii_str_and_utf8_bytes_produce_same_text(fixture_text):
    html = fixture_text("portuguese.html")

    from_string = Strainer().feed(html)
    from_bytes = Strainer().feed(html.encode("utf-8"))

    assert isinstance(from_string, Tag)
    assert isinstance(from_bytes, Tag)
    assert normalized_text(from_string) == normalized_text(from_bytes)
    assert "recuperação da biblioteca" in normalized_text(from_string)
    assert "Voluntários" in normalized_text(from_string)


def test_utf16_bom_bytes_match_unicode_input(fixture_text):
    html = fixture_text("portuguese.html")

    from_string = Strainer().feed(html)
    from_utf16 = Strainer().feed(html.encode("utf-16"))

    assert normalized_text(from_utf16) == normalized_text(from_string)
    assert "programação inclui leitura" in normalized_text(from_utf16)


PARSERS = [
    "html5lib",
    "html.parser",
    pytest.param(
        "lxml",
        marks=pytest.mark.skipif(
            importlib.util.find_spec("lxml") is None,
            reason="optional lxml dependency is not installed",
        ),
    ),
]


@pytest.mark.parametrize("parser", PARSERS)
def test_iso_2022_jp_document_is_decoded_before_utf8_fast_path(parser):
    japanese = "日本語を含む記事です。文字コードを保持して本文を正しく抽出します。"
    html = f"<main><article><p>{japanese}</p></article></main>"

    result = Strainer(parser=parser).feed(html.encode("iso-2022-jp"))

    assert normalized_text(result) == japanese


@pytest.mark.parametrize("parser", PARSERS)
def test_iso_2022_jp_single_byte_esc_j_does_not_trigger_decoder(parser):
    markup = (
        "<meta charset=utf-8><p>Some text \x1b(J and enough content after "
        r"C:\files.</p>"
    )

    assert normalized_text(Strainer(parser=parser).feed(markup.encode("utf-8"))) == normalized_text(
        Strainer(parser=parser).feed(markup)
    )


@pytest.mark.parametrize("parser", PARSERS)
def test_iso_2022_jp_reset_only_esc_b_does_not_trigger_decoder(parser):
    markup = (
        "<meta charset=utf-8><p>Reset escape \x1b(B followed by enough ordinary "
        "text for extraction without losing the reset sequence.</p>"
    )

    assert normalized_text(Strainer(parser=parser).feed(markup.encode("utf-8"))) == normalized_text(
        Strainer(parser=parser).feed(markup)
    )


@pytest.mark.parametrize("parser", PARSERS)
def test_iso_2022_jp_shifted_br_like_bytes_are_not_preprocessed(parser):
    # Under ISO-2022-JP, this exact shifted byte sequence decodes as the text
    # 錫鮠錫鮠. Raw ASCII BR preprocessing must not reinterpret its bytes as tags.
    probe = b'<main><article><p>' + b'\x1b$B<br><br>\x1b(B' + b'</p></article></main>'

    result = Strainer(parser=parser).feed(probe)

    assert normalized_text(result) == "錫鮠錫鮠"


@pytest.mark.parametrize("parser", PARSERS)
def test_legacy_bytes_follow_configured_parser_without_raising(parser):
    fixture = (FIXTURES / "windows1252_charset.html").read_bytes()

    result = Strainer(parser=parser).feed(fixture)

    text = normalized_text(result)
    assert "Café" in text
    assert "Windows-1252 characters" in text
    assert "extract reliably" in text
    if parser == "html5lib":
        # Only html5lib guarantees HTML5's ISO-8859-1 -> windows-1252 alias;
        # html.parser and lxml intentionally retain BeautifulSoup's own policy.
        assert text == (
            "“Café” is quoted using Windows-1252 characters, and the prose is "
            "deliberately long enough to extract reliably."
        )


@pytest.mark.parametrize("parser", PARSERS)
@pytest.mark.parametrize("encoding", ["utf-32-le", "utf-32-be"])
def test_utf32_bom_bytes_match_unicode_input(parser, encoding, fixture_text):
    html = fixture_text("portuguese.html")
    bom = b"\xff\xfe\x00\x00" if encoding == "utf-32-le" else b"\x00\x00\xfe\xff"
    payload = bom + html.encode(encoding)

    result = Strainer(parser=parser).feed(payload)

    assert normalized_text(result) == normalized_text(Strainer(parser=parser).feed(html))
    assert "programação inclui leitura" in normalized_text(result)


@pytest.mark.parametrize("parser", PARSERS)
@pytest.mark.parametrize("declaration", ["latin1", "ISO_8859-1:1987"])
def test_legacy_charset_aliases_preserve_extractable_ascii(parser, declaration):
    fixture = (FIXTURES / "windows1252_charset.html").read_bytes()
    fixture = fixture.replace(b"iso-8859-1", declaration.encode("ascii"))

    result = Strainer(parser=parser).feed(fixture)

    text = normalized_text(result)
    assert "Windows-1252 characters" in text
    assert "extract reliably" in text
    if parser == "html5lib":
        assert "“Café”" in text


@pytest.mark.parametrize("parser", PARSERS)
@pytest.mark.parametrize(
    "deceptive_markup",
    [
        b'<!-- <meta charset="shift_jis"> -->',
        b'<script>const ignored = \'<meta charset="shift_jis">\';</script>',
        b'<meta name="description" content="shift_jis">',
    ],
)
def test_non_declaration_charset_text_does_not_override_utf8(parser, deceptive_markup):
    body = (
        '<main><article><p>Uma página em português contém informações suficientes '
        'para a codificação UTF-8 ser preservada sem alterar café, ação ou coração.</p>'
        '</article></main>'
    )
    payload = deceptive_markup + b'<meta charset="utf-8">' + body.encode("utf-8")

    result = Strainer(parser=parser).feed(payload)

    assert "codificação UTF-8" in normalized_text(result)
    assert "café, ação ou coração" in normalized_text(result)
    assert "cafÃ©" not in normalized_text(result)


@pytest.mark.parametrize("parser", PARSERS)
@pytest.mark.parametrize(
    "label_probe",
    [
        b'<meta charset="bogus-label"><meta charset="utf-8">',
        b'<meta http-equiv="content-type" content="text/html; charset=shift_jis; boundary=ignore">',
        b'<meta charset="x-user-defined">',
        b'<meta charset="utf-16">',
    ],
)
def test_valid_utf8_ignores_misleading_in_band_labels(parser, label_probe):
    text = (
        "Um documento UTF-8 válido contém café, coração e prosa suficiente para ser "
        "extraído sem confiar no rótulo incorreto declarado acima."
    )
    payload = label_probe + b"<main><article><p>" + text.encode("utf-8") + b"</p></article></main>"

    result = Strainer(parser=parser).feed(payload)

    assert normalized_text(result) == text


@pytest.mark.parametrize("parser", PARSERS)
def test_bogus_first_charset_label_never_raises(parser):
    payload = (
        b'<meta charset="definitely-not-a-real-encoding">'
        + '<main><article><p>Valid UTF-8 text with café and enough words to remain extractable.</p></article></main>'.encode("utf-8")
    )

    result = Strainer(parser=parser).feed(payload)

    assert "Valid UTF-8 text with café" in normalized_text(result)


@pytest.mark.parametrize("parser", PARSERS)
@pytest.mark.parametrize(
    "label",
    [
        b"definitely-not-a-real-encoding",
        b"x-user-defined",
        b'windows-1252; boundary=ignore',
    ],
)
def test_unknown_or_parameterized_labels_with_non_utf8_bytes_do_not_raise(parser, label):
    # Invalid UTF-8 forces BeautifulSoup/parser-owned detection. Unknown labels,
    # x-user-defined, and MIME-style trailing parameters must remain recoverable
    # parser inputs rather than becoming webencodings lookup exceptions.
    payload = (
        b'<meta charset="'
        + label
        + b'">'
        + b'<main><article><p>ASCII prose remains extractable despite the byte '
        + b"\xff"
        + b" in the source, with enough context for the scorer.</p></article></main>"
    )

    result = Strainer(parser=parser).feed(payload)

    text = normalized_text(result)
    assert "ASCII prose remains extractable despite the byte" in text
    assert "enough context for the scorer" in text


@pytest.mark.parametrize("parser", PARSERS)
def test_full_head_decoy_does_not_make_parser_misdetect_utf8(parser):
    payload = (
        b'<!doctype html><html><head><title>UTF-8</title>'
        b'<meta name="description" content="shift_jis">'
        b'<meta http-equiv="content-type" content="text/html; charset=windows-1252">'
        b'<script>const decoy = "<meta charset=shift_jis>";</script></head>'
        b'<body><main><article><p>'
        + "Texto UTF-8 completo com ações, café e coração suficiente para extração."
        .encode("utf-8")
        + b'</p></article></main></body></html>'
    )

    result = Strainer(parser=parser).feed(payload)

    assert normalized_text(result) == (
        "Texto UTF-8 completo com ações, café e coração suficiente para extração."
    )


@pytest.mark.parametrize("parser", PARSERS)
def test_undeclared_utf8_bytes_match_str(parser):
    html = (
        "<main><article><p>Conteúdo UTF-8 sem declaração, com café, coração, ações e "
        "prosa suficiente para uma extracção confiável.</p></article></main>"
    )

    assert normalized_text(Strainer(parser=parser).feed(html.encode("utf-8"))) == html[html.index("Conteúdo"):html.index("</p>")]


@pytest.mark.parametrize("parser", PARSERS)
def test_malformed_utf8_bom_uses_replacement_instead_of_raising(parser):
    payload = b"\xef\xbb\xbf<p>Valid ASCII before \xff and after, with enough text for extraction.</p>"

    result = Strainer(parser=parser).feed(payload)

    text = normalized_text(result)
    assert "Valid ASCII before" in text
    assert "and after" in text
    assert "\ufffd" in text


@pytest.mark.parametrize("parser", PARSERS)
def test_truncated_utf16_bom_uses_replacement_instead_of_raising(parser):
    # UTF-16 LE BOM followed by one complete pair and a truncated final code unit.
    payload = b"\xff\xfe" + "<".encode("utf-16-le") + b"p"

    result = Strainer(parser=parser).feed(payload)

    assert normalized_text(result) == normalized_text(Strainer(parser=parser).feed("<\ufffd"))


def test_utf8_bom_replacement_text_matches_equivalent_str():
    payload = b"\xef\xbb\xbf<\xff"

    assert normalized_text(Strainer().feed(payload)) == normalized_text(
        Strainer().feed("<\ufffd")
    )


@pytest.mark.parametrize("parser", PARSERS)
def test_utf8_bytes_without_bom_match_unicode_input(parser, fixture_text):
    html = fixture_text("portuguese.html")

    result = Strainer(parser=parser).feed(html.encode("utf-8"))

    assert normalized_text(result) == normalized_text(Strainer(parser=parser).feed(html))


def test_prettify_returns_string(fixture_text):
    result = Strainer(prettify=True).feed(fixture_text("blog_article.html"))

    assert isinstance(result, str)
    assert result.lstrip().startswith("<div")
    assert "Building a Better Field Notebook" in result


def test_add_score_preserves_content_and_records_exact_audit_score():
    probe = (
        '<main><section id="related"><p>'
        + "foo, " * 40
        + "</p><p>"
        + "bar, " * 40
        + "</p></section></main>"
    )

    without_scores = Strainer().feed(probe)
    with_scores = Strainer(add_score=True).feed(probe)

    assert normalized_text(with_scores) == normalized_text(without_scores)
    assert len(normalized_text(with_scores)) == 399
    section = with_scores.find("section", id="related")
    assert section is not None
    assert float(section["score"]) == 36.0


def test_add_score_does_not_change_article_threshold_retry_choice():
    # The aggressive pass sees only the short article.  Its unannotated markup is
    # 106 bytes; adding score attributes makes 127 bytes. Threshold 115 therefore
    # lies strictly between the two and catches premature annotation.
    # The retry must therefore expose the longer community section in both modes.
    html = (
        '<main><section id="short" class="article">'
        '<p>Short text, with enough words for scoring.</p></section>'
        '<section id="long" class="community">'
        + "".join("<p>community details, and context. </p>" for _ in range(10))
        + "</section></main>"
    )

    plain = Strainer(article_threshold=115).feed(html)
    scored = Strainer(add_score=True, article_threshold=115).feed(html)

    assert normalized_text(scored) == normalized_text(plain)
    assert [section["id"] for section in plain.find_all("section")] == ["short", "long"]
    assert [section["id"] for section in scored.find_all("section")] == ["short", "long"]


def test_add_score_records_finite_exact_score_on_blog_fixture(fixture_text):
    result = Strainer(add_score=True).feed(fixture_text("blog_article.html"))

    scored = [(tag.name, float(tag["score"])) for tag in result.find_all(score=True)]
    assert scored == [
        ("article", 171.0),
        ("p", 5.0),
        ("p", 6.0),
        ("p", 6.0),
        ("p", 4.0),
    ]
    assert all(score == score and score not in (float("inf"), float("-inf")) for _, score in scored)


@pytest.mark.parametrize(
    "parser",
    [
        "html5lib",
        "html.parser",
        pytest.param(
            "lxml",
            marks=pytest.mark.skipif(
                importlib.util.find_spec("lxml") is None,
                reason="optional lxml dependency is not installed",
            ),
        ),
    ],
)
def test_supported_parsers_return_content(fixture_text, parser):
    result = Strainer(parser=parser).feed(fixture_text("blog_article.html"))

    assert isinstance(result, Tag)
    assert result.name == "div"
    assert "repeatable heading" in normalized_text(result)


@pytest.mark.parametrize(
    "parser",
    [
        "html5lib",
        "html.parser",
        pytest.param(
            "lxml",
            marks=pytest.mark.skipif(
                importlib.util.find_spec("lxml") is None,
                reason="optional lxml dependency is not installed",
            ),
        ),
    ],
)
def test_single_paragraph_fragment_with_each_parser(parser):
    text = (
        "A single paragraph fragment has enough prose to survive extraction, "
        "even though it does not come wrapped in a complete document."
    )

    result = Strainer(parser=parser).feed(f"<p>{text}</p>")

    assert isinstance(result, Tag)
    assert result.name == "div"
    assert normalized_text(result) == text
    assert result.find("p") is not None
    assert result.find("html") is None
    assert result.find("body") is None


@pytest.mark.parametrize("parser", PARSERS)
def test_feed_preserves_direct_text_around_winning_container(parser):
    prefix = "prefix before the article."
    paragraph = "Example with enough content for the scoring threshold."
    suffix = "suffix after the article."

    result = Strainer(parser=parser).feed(f"{prefix}<p>{paragraph}</p>{suffix}")

    assert normalized_text(result) == f"{prefix} {paragraph} {suffix}"


def test_empty_input_falls_back_to_empty_wrapper():
    result = Strainer().feed("")

    assert isinstance(result, Tag)
    assert result.name == "div"
    assert normalized_text(result) == ""


def test_sanitisation_that_empties_candidate_uses_cleaned_body_fallback():
    # Exact audit probe: an input element makes sanitize extract the candidate.
    probe = '<main><section class="article"><input><p>' + "text " * 12 + "</p></section></main>"

    result = Strainer().feed(probe)

    assert normalized_text(result) == " ".join(["text"] * 12)
    assert result.find("section") is not None


def test_non_aggressive_retry_preserves_unlikely_named_article():
    prose = (
        "A commentary article was filtered by the aggressive class heuristic, but "
        "its complete prose still qualifies on the non-aggressive retry. "
    ) * 2
    result = Strainer().feed(f'<main><article class="commentary"><p>{prose}</p></article></main>')

    assert normalized_text(result) == " ".join(prose.split())
    assert "complete prose still qualifies" in normalized_text(result)
    # A fallback wraps the body's <main>.  A genuine non-aggressive retry finds
    # the article as the winner and returns it directly in the result wrapper.
    assert result.find("main") is None
    # demote_divs leaves the article intact, but the paragraph itself wins on the
    # retry.  Fallback would instead have retained the enclosing <main>.
    assert [child.name for child in result.children if isinstance(child, Tag)] == ["p"]


def test_cleaned_fallback_retains_content_but_removes_unwanted_tags():
    html = (
        "<head><script>tracking()</script><style>.x { display: none }</style></head>"
        "<main><p>Short.</p><form>secret form</form></main>"
    )

    result = Strainer().feed(html)

    assert normalized_text(result) == "Short."
    assert result.find(["head", "script", "style", "form"]) is None


def test_invalid_parser_raises_value_error():
    with pytest.raises(ValueError, match="parser|html5lib|lxml|html.parser"):
        Strainer(parser="xml")


def test_page_without_article_falls_back_to_cleaned_body_contents(fixture_text):
    result = Strainer().feed(fixture_text("no_article.html"))

    assert isinstance(result, Tag)
    assert result.name == "div"
    text = normalized_text(result)
    assert "Community directory" in text
    assert "Garden club" in text
    assert "Repair cafe" in text
    assert "Browse by name or activity" in text


def test_feed_preserves_prose_spaces_across_source_lines_and_pre_line_breaks():
    preformatted = "alpha()\nbeta()\n    gamma()"
    html = f"""
    <article>
      <p>This is a carefully written article with great
      ones that remain separated when the source line ends. It has enough
      ordinary prose for extraction to select the content.</p>
      <pre>{preformatted}</pre>
    </article>
    """

    result = Strainer().feed(html)

    assert "great onesthat" not in normalized_text(result)
    assert "great ones that" in normalized_text(result)
    assert result.pre.get_text() == preformatted


@pytest.mark.parametrize("with_breaks", [False, True])
def test_feed_handles_deep_documents_without_recursive_break_conversion(with_breaks):
    breaks = "<br><br>" if with_breaks else " "
    html = (
        "<main>" + "<section>" * 1000
        + f"<p>Deep prose{breaks}that remains extractable across nested sections.</p>"
        + "</section>" * 1000 + "</main>"
    )

    result = Strainer().feed(html)

    assert "Deep prose" in normalized_text(result)
    assert "remains extractable" in normalized_text(result)
    assert result.find("br") is None


def test_prettify_deep_document_uses_iterative_fallback():
    html = "<main>" + "<section>" * 1000 + (
        "<p>Deep preformatted output retains content across nested sections.</p>"
    ) + "</section>" * 1000 + "</main>"

    result = Strainer(prettify=True).feed(html)

    assert isinstance(result, str)
    assert "Deep preformatted output retains content" in result
    assert result.lstrip().startswith("<div")


def test_feed_does_not_rewrite_br_text_in_attributes_or_rcdata():
    html = """
    <article title="literal <br><br>">
      <p>This article has enough prose to survive extraction while preserving
      literal break markup in both an attribute and RCDATA content.</p>
      <textarea>literal <br><br> value</textarea>
    </article>
    """

    result = Strainer().feed(html)

    assert result.article["title"] == "literal <br><br>"
    assert result.textarea.string == "literal <br><br> value"


def test_debug_candidate_logging_is_gated_before_formatting(monkeypatch):
    from strainer import strainer as module

    monkeypatch.setattr(module.log, "isEnabledFor", lambda level: False)

    def fail_debug(*args, **kwargs):
        raise AssertionError("disabled debug logging was called")

    monkeypatch.setattr(module.log, "debug", fail_debug)
    result = Strainer().feed(
        "<article><p>This paragraph contains enough ordinary article prose, "
        "with context and punctuation, to be scored for extraction.</p></article>"
    )

    assert normalized_text(result)


def test_feed_does_not_return_empty_document_regression(fixture_text):
    result = Strainer().feed(fixture_text("blog_article.html"))

    assert normalized_text(result)
    assert result.find(string=lambda text: bool(text and "repeatable heading" in text))
