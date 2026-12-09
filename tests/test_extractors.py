"""HTML to text, on markup written for these tests"""

from lxx.esoterica.extractors import html_to_text


def test_blocks_break_lines_and_entities_decode() -> None:
    html = "<p>One &amp; two</p><p>Three<br>four</p><style>p{}</style><i>five</i>"
    assert html_to_text(html) == "\nOne & two\n\nThree\nfour\nfive"


def test_table_cells_join_on_one_line() -> None:
    assert html_to_text("<table><tr><td>a</td><td>b</td></tr></table>") == "\n\nab\n\n"


def test_note_references_are_dropped() -> None:
    html = (
        '<p>A word<sup><a id="x" /><small><a href="#note"><font size="1">12</font></a>'
        "</small></sup> and more.</p>"
    )
    assert html_to_text(html) == "\nA word and more.\n"


def test_superscript_without_an_internal_link_stays() -> None:
    assert html_to_text("<p>the 4<sup>th</sup> <a href='#x'>key</a></p>") == "\nthe 4th key\n"
