import gc
import inspect
import sys
import time
import weakref

from bs4 import BeautifulSoup
from bs4.element import Tag
import pytest

from strainer import scorers


def soup(html):
    return BeautifulSoup(html, "html5lib")


def test_link_density_golden():
    # Frozen from the Python 2 reference; rounded values avoid parser-version
    # serialisation differences while preserving the scoring ratio.
    document = soup(
        '<div id="mixed">Alpha <a>beta gamma</a> delta <a>epsilon</a>.</div>'
        '<p id="empty"></p>'
    )

    assert round(scorers.link_density(document.find(id="mixed")), 3) == 0.607
    assert round(scorers.link_density(document.find(id="empty")), 3) == 0.0


def test_semantic_aria_and_singleton_weights_golden():
    # Python 2 values produced by tests/generate_py2_goldens.py.
    document = soup(
        '<div id="positive" class="article shadow" aria-relevant="additions"></div>'
        '<div id="negative" class="sidebar social" aria-hidden="true" aria-controls="x"></div>'
        '<strong id="formatting" class="body"></strong>'
    )

    actual = [
        (
            el["id"],
            scorers.semantic(el),
            scorers.aria(el),
            scorers.singleton(el),
        )
        for el in document.find_all(id=True)
    ]
    assert actual == [
        ("positive", 25, 10, 40),
        ("negative", -50, -40, -85),
        ("formatting", 0, 0, 0),
    ]


def test_text_blocks_and_highest_golden():
    # Frozen by tests/generate_py2_goldens.py under Python 2.7 with the original
    # vendored bs4/html5lib.  The length bonus intentionally uses integer floor
    # division for Python 2 parity: div/parent 130.0, p/first 5.0, p/second 6.0.
    document = soup(
        '''<html><body>
<section id="section"><div id="parent" class="article-body"><p id="first">A carefully written opening paragraph contains enough words, punctuation, and detail to cross the threshold.</p><p id="second">A second paragraph adds related context, examples, and another comma, while remaining part of the same article.</p></div></section>
<aside id="aside"><p id="short">Short.</p><p id="links"><a>alpha</a> <a>beta</a> <a>gamma</a> <a>delta</a></p></aside>
</body></html>'''
    )

    candidates = scorers.text_blocks(document, 25)
    actual = [
        (el.name, el["id"], round(candidates[el]["score"], 3))
        for el in document.find_all(["a", "div", "li", "ol", "p"])
        if el in candidates
    ]
    winner = scorers.highest(candidates)

    assert actual == [
        ("div", "parent", 130.0),
        ("p", "first", 5.0),
        ("p", "second", 6.0),
    ]
    assert (winner["el"].name, winner["el"]["id"], round(winner["score"], 3)) == (
        "div",
        "parent",
        130.0,
    )


def test_equal_paragraphs_aggregate_with_python2_structural_keys():
    # Python 2 golden generated against the reference: two structurally equal
    # paragraphs contribute to one paragraph record scored 79, while their
    # article totals 54.  The paragraph is therefore the winner.
    repeated = "sample " * 5
    document = soup(
        '<main><article>'
        f'<p class="article">{repeated}</p>'
        f'<p class="article">{repeated}</p>'
        '</article></main>'
    )
    paragraphs = document.find_all("p")
    assert paragraphs[0] == paragraphs[1]

    candidates = scorers.text_blocks(document)
    article = document.article
    paragraph_record = candidates[paragraphs[0]]

    assert len([record for record in candidates.values() if record["el"].name == "p"]) == 1
    assert paragraph_record["score"] == 79
    assert candidates[article]["score"] == 54
    assert paragraph_record["el"] is next(key for key in candidates if key.name == "p")
    assert scorers.highest(candidates)["el"] is paragraph_record["el"]


def test_deep_equal_subtrees_do_not_recurse_during_grouping():
    subtree = "<section>" * 1000 + "<p>prose, with enough ordinary text for scoring.</p>" + "</section>" * 1000
    document = soup("<main><div>" + subtree + "</div><div>" + subtree + "</div></main>")

    candidates = scorers.text_blocks(document)
    winner = scorers.highest(candidates)

    paragraphs = document.find_all("p")
    assert winner is not None
    assert candidates[paragraphs[0]]["score"] == candidates[paragraphs[1]]["score"] == 6
    assert len(candidates) >= 3


def test_add_score_annotates_every_equal_occurrence_by_identity():
    repeated = "same article prose, with enough detail for a stable candidate."
    document = soup(
        f'<main><article><p class="article">{repeated}</p>'
        f'<p class="article">{repeated}</p></article></main>'
    )
    candidates = scorers.text_blocks(document)
    paragraphs = document.find_all("p")
    shared = candidates[paragraphs[0]]
    assert shared is candidates[paragraphs[1]]

    scorers.annotate_scores(document, candidates)

    assert paragraphs[0] == paragraphs[1]
    assert paragraphs[0]["score"] == paragraphs[1]["score"]
    assert shared["score"] == 81


def test_candidate_map_preserves_copy_and_dict_contract():
    document = soup(
        '<main><p>ordinary paragraph with enough text for scoring.</p>'
        '<div><p>another ordinary paragraph with enough text for scoring.</p></div></main>'
    )
    candidates = scorers.text_blocks(document)

    copied = candidates.copy()
    list_snapshot = list(candidates)
    expected_length = len(candidates)

    assert type(candidates) is dict
    assert candidates != {}
    assert len(candidates) == expected_length >= 3
    assert list_snapshot == list(copied) and len(list_snapshot) == expected_length
    assert isinstance(copied, dict) and copied != {}
    assert copied[document.p] is candidates[document.p]
    copied_item = copied.popitem()
    assert isinstance(copied_item[0], Tag)
    copied.clear()
    assert len(copied) == 0 and copied == {}
    assert len(candidates) == expected_length


def test_candidate_map_update_is_visible_to_structural_aliases():
    repeated = "equal paragraph prose with enough detail for scoring."
    document = soup(f"<main><p>{repeated}</p><p>{repeated}</p></main>")
    first, second = document.find_all("p")
    candidates = scorers.text_blocks(document)
    replacement = {"score": 321.0, "el": second}

    candidates.update({second: replacement})

    assert candidates[first] is replacement
    assert candidates[second] is replacement
    assert candidates == dict(candidates)
    assert not candidates != dict(candidates)


def test_candidate_index_does_not_keep_discarded_dom_alive():
    document = soup(
        "<main><p>paragraph prose with enough text to qualify for scoring.</p></main>"
    )
    reference = weakref.ref(document)
    scorers.text_blocks(document)

    del document
    gc.collect()

    assert reference() is None


def test_text_blocks_does_not_change_process_recursion_limit():
    original = sys.getrecursionlimit()
    subtree = "<section>" * 1000 + "<p>deep prose, enough text for scoring.</p>" + "</section>" * 1000
    document = soup("<main><div>" + subtree + "</div></main>")

    first = scorers.text_blocks(document)
    second = scorers.text_blocks(soup("<main><p>ordinary prose, enough to score.</p></main>"))

    assert first and second
    assert sys.getrecursionlimit() == original


def test_annotate_empty_candidates_skips_indexing(monkeypatch):
    document = soup("<main><section><p>deep document content.</p></section></main>")

    def fail_index(*args, **kwargs):
        raise AssertionError("empty candidates triggered index construction")

    monkeypatch.setattr(scorers, "_index_tree", fail_index)

    assert scorers.annotate_scores(document, {}) is document


def test_clear_candidates_before_annotation_writes_no_scores():
    document = soup(
        '<main><section><p>candidate prose with enough content for a score.</p></section></main>'
    )
    candidates = scorers.text_blocks(document)
    candidates.clear()

    scorers.annotate_scores(document, candidates)

    assert document.find(score=True) is None
    assert document.find_all(attrs={"score": True}) == []


def test_plain_candidate_map_pop_setdefault_and_popitem_contract():
    document = soup(
        '<main><p>ordinary paragraph with enough text for scoring.</p>'
        '<p>second ordinary paragraph with enough text for scoring.</p></main>'
    )
    candidates = scorers.text_blocks(document)
    existing = next(iter(candidates))

    existing_record = candidates[existing]
    assert candidates.pop(existing) is existing_record
    assert existing not in candidates
    inserted_tag = BeautifulSoup("<p>inserted</p>", "html.parser").p
    inserted = {"score": 7.0, "el": inserted_tag}
    assert candidates.setdefault(inserted_tag, inserted) is inserted
    assert candidates[inserted_tag] is inserted
    key, value = candidates.popitem()
    assert isinstance(key, Tag)
    assert isinstance(value, dict)
    assert key in (inserted_tag, *document.find_all("p"))
    copy = candidates.copy()
    copy_key, copy_value = copy.popitem()
    assert isinstance(copy_key, Tag)
    assert isinstance(copy_value, dict)


def test_candidate_map_replacement_and_delete_apply_to_all_equal_aliases():
    repeated = "equal paragraph prose with enough detail for scoring."
    document = soup(f"<main><p>{repeated}</p><p>{repeated}</p></main>")
    first, second = document.find_all("p")
    candidates = scorers.text_blocks(document)
    replacement = {"score": 123.5, "el": second}

    candidates[second] = replacement

    assert candidates[first] is replacement
    assert candidates[second] is replacement
    del candidates[first]
    assert first not in candidates
    assert second not in candidates
    with pytest.raises(KeyError):
        candidates[second]


def test_highest_empty_candidates_is_none():
    # Frozen from the Python 2 reference behaviour.
    assert scorers.highest({}) is None


def test_highest_ties_keep_deterministic_candidate_order():
    first = soup("<div id='first'></div>").find(id="first")
    second = soup("<div id='second'></div>").find(id="second")
    candidates = {
        first: {"score": 10.0, "el": first},
        second: {"score": 10.0, "el": second},
    }

    # sorted() is stable, matching the Python 2 implementation: the first
    # candidate inserted remains the deterministic tie winner.
    assert scorers.highest(candidates)["el"] is first


def test_floor_division_preserves_python2_winner():
    # Construct exact 25-character bodies without depending on fixture spacing.
    left_text = ["L" * 24 + ",", *(["L" * 25] * 4)]
    right_text = ["R" * 99] * 5
    document = soup(
        "<main>"
        f'<article><section id="left" class="article">'
        + "".join(f"<p>{text}</p>" for text in left_text)
        + "</section></article>"
        f'<article><section id="right" class="article">'
        + "".join(f"<p>{text}</p>" for text in right_text)
        + "</section></article></main>"
    )

    candidates = scorers.text_blocks(document)
    left = document.find(id="left")
    right = document.find(id="right")
    assert (candidates[left]["score"], candidates[right]["score"]) == (36.0, 35.0)

    # True division would give the 99-character right section 39.95 and choose
    # the wrong article; Python 2 floor division chooses left.
    assert scorers.highest(candidates)["el"] is left


def test_extend_keeps_order_and_both_sibling_inclusion_rules():
    # Regression for moving the best candidate before iterating its parent and
    # for returning an empty BeautifulSoup skeleton.  Each inclusion path is
    # represented independently: score-only, paragraph-only, and rejected.
    document = soup(
        '<main id="source">'
        '<aside id="score-only">Short score-only block</aside>'
        '<p id="paragraph-only">Paragraph-only text. This sentence is deliberately longer than eighty characters and contains no links.</p>'
        '<p id="rejected">Short words</p>'
        '<div id="best"><p>Chosen article text with punctuation, detail and enough context for extraction.</p></div>'
        '<section id="rejected-score">Too weak by score</section>'
        '</main>'
    )
    score_only, best, rejected_score = [
        document.find(id=value)
        for value in ("score-only", "best", "rejected-score")
    ]
    candidates = {
        score_only: {"score": 10, "el": score_only},
        best: {"score": 20, "el": best},
        rejected_score: {"score": 9, "el": rejected_score},
    }

    result = scorers.extend(candidates[best], candidates)

    assert result.name == "div"
    assert [tag.get("id") for tag in result.find_all(recursive=False)] == [
        "score-only",
        "paragraph-only",
        "best",
    ]
    assert "Short score-only block" in result.get_text(" ", strip=True)
    assert "Paragraph-only text" in result.get_text(" ", strip=True)
    assert "Short words" not in result.get_text(" ", strip=True)
    assert "Too weak by score" not in result.get_text(" ", strip=True)


def test_extend_container_preserves_direct_text_around_winner():
    prefix = "prefix before the article. "
    suffix = " suffix after the article."
    paragraph = "Example with enough content for the scoring threshold."
    for parser in ("html5lib", "html.parser"):
        document = BeautifulSoup(prefix + f"<p>{paragraph}</p>" + suffix, parser)
        best = scorers.highest(scorers.text_blocks(document))

        result = scorers.extend(best, scorers.text_blocks(document))

        assert " ".join(result.get_text(" ", strip=True).split()) == (
            " ".join((prefix + paragraph + suffix).split())
        )


def test_extend_unwraps_document_content_but_skips_non_content_nodes():
    from bs4.element import Comment, Doctype, ProcessingInstruction

    document = BeautifulSoup(
        "<!doctype html><!--before--><?probe ignored?><head><title>ignored</title></head>"
        "<body>direct text<p>paragraph text</p>tail</body>",
        "html5lib",
    )
    winner = scorers.highest(scorers.text_blocks(document))
    # Force document-winner unwrapping independently of incidental scoring.
    winner = {"score": 20, "el": document}

    result = scorers.extend(winner, {})

    assert result.get_text("", strip=True) == "direct textparagraph texttail"
    assert not result.find(["head", "title"])
    assert not any(
        isinstance(node, (Comment, Doctype, ProcessingInstruction))
        for node in result.descendants
    )


def test_extend_includes_all_structurally_equal_qualified_siblings():
    document = soup(
        '<main><aside class="item">same</aside>'
        '<div id="best">chosen</div>'
        '<aside class="item">same</aside></main>'
    )
    first, second = document.find_all("aside")
    assert first == second
    structural_record = {"score": 20, "el": first}
    candidates = {first: structural_record, document.find(id="best"): {"score": 30, "el": document.find(id="best")}}

    result = scorers.extend(candidates[document.find(id="best")], candidates)

    assert [node.name for node in result.find_all(recursive=False)] == ["aside", "div", "aside"]
    assert len(result.find_all("aside")) == 2


def test_extend_rejects_structurally_equal_unqualified_sibling():
    document = soup(
        '<main><aside class="item">same</aside>'
        '<div id="best">chosen</div>'
        '<aside class="item">same</aside></main>'
    )
    first, second = document.find_all("aside")
    assert first == second
    best = document.find(id="best")
    candidates = {
        first: {"score": 9, "el": first},
        best: {"score": 30, "el": best},
    }

    result = scorers.extend(candidates[best], candidates)

    assert result.find_all(recursive=False) == [best]
    assert second.parent is document.main


def test_extend_detached_ordinary_winner_uses_best_itself():
    document = BeautifulSoup("<div id='detached'>kept</div>", "html.parser")
    best = document.div.extract()

    result = scorers.extend({"el": best, "score": 20}, {})

    assert result.find("div", id="detached") is not None
    assert result.get_text(strip=True) == "kept"


def test_extend_compares_best_sibling_by_identity():
    document = soup(
        '<main><div><span>Duplicate markup.</span></div>'
        '<div><span>Duplicate markup.</span></div></main>'
    )
    first, best = document.find("main").find_all("div", recursive=False)
    assert first == best  # bs4 structural equality is why `==` is unsafe here.

    result = scorers.extend({"score": 20, "el": best}, {})

    assert len(result.find_all(recursive=False)) == 1
    assert result.find_all(recursive=False)[0] is not first
    assert result.find_all(recursive=False)[0].get_text(strip=True) == "Duplicate markup."


def test_sanitize_uses_identity_lookup_before_mutating_tags(monkeypatch):
    # Exact add_score audit probe: mutating the section score must not change the
    # candidate key before the section is pruned.
    document = soup(
        "<main><section id='related'><p>" + "foo, " * 40 + "</p><p>"
        + "bar, " * 40 + "</p></section></main>"
    )
    candidates = scorers.text_blocks(document)
    section = document.section

    def fail_hash(_tag):
        raise AssertionError("sanitize hashed a Tag during candidate lookup")

    monkeypatch.setattr(Tag, "__hash__", fail_hash)
    scorers.sanitize(document, candidates, add_score=True)

    assert section["score"] == 36.0


def test_text_blocks_handles_flat_800_paragraph_page_without_quadratic_scan():
    markup = "<main><article>" + "".join(
        f"<p>Paragraph {index} contains enough ordinary words, context and punctuation.</p>"
        for index in range(800)
    ) + "</article></main>"
    document = soup(markup)

    started = time.monotonic()
    candidates = scorers.text_blocks(document)
    elapsed = time.monotonic() - started

    assert len(candidates) == 802
    # The historical parent-membership checks take about 12 seconds in the
    # audit environment.  Identity lookups should comfortably fit this bound
    # while allowing loaded CI workers ample headroom.
    assert elapsed < 5.0


def test_levenshtein_accepts_bytes_and_mixed_ascii_without_raising():
    # ASCII-only mixed normalisation is a Python 2 str/unicode boundary
    # concession; two bytes operands remain byte-for-byte.
    assert scorers.levenshtein(b"abc", "abc") == 0
    assert scorers.levenshtein(b"\xff", b"\xfe") == 1
    assert scorers.levenshtein(b"\xff", "ÿ") == 1
    assert scorers.levenshtein(b"\xffa", "a") == 1
    assert scorers.levenshtein("café", "cafe") == 1


def test_helper_parameter_names_preserve_public_keywords():
    assert list(inspect.signature(scorers.link_density).parameters) == ["el"]
    assert list(inspect.signature(scorers.aria).parameters) == ["el"]
    assert list(inspect.signature(scorers.semantic).parameters) == ["el"]
    assert list(inspect.signature(scorers.singleton).parameters) == ["el"]
    assert list(inspect.signature(scorers.text_blocks).parameters) == [
        "soup",
        "min_text_length",
    ]
    assert list(inspect.signature(scorers.highest).parameters) == ["candidates"]
    assert list(inspect.signature(scorers.extend).parameters) == [
        "best_candidate",
        "candidates",
    ]
    assert list(inspect.signature(scorers.sanitize).parameters) == [
        "soup",
        "candidates",
        "add_score",
        "min_text_length",
        "length_threshold",
    ]
    assert list(inspect.signature(scorers.levenshtein).parameters) == ["a", "b"]
