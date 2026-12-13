"""Model HTML fragments are converted to clean Markdown."""

from fpsc.textfmt import clean_model_markdown


def test_br_becomes_line_break():
    assert clean_model_markdown("one<br>two") == "one\ntwo"


def test_br_inside_table_becomes_space():
    assert clean_model_markdown("| a | b<br>c |") == "| a | b c |"


def test_formatting_tags_are_stripped():
    assert clean_model_markdown("<b>bold</b> and <i>italic</i>") == "bold and italic"


def test_list_items_become_bullets():
    assert clean_model_markdown("<ul><li>first</li><li>second</li></ul>") == "- first\n- second"


def test_code_fence_is_preserved():
    text = "```html\nline<br>\n```"
    assert clean_model_markdown(text) == text


def test_extra_blank_lines_collapsed():
    assert clean_model_markdown("a\n\n\n\nb") == "a\n\nb"


def test_empty_input():
    assert clean_model_markdown(None) == ""
    assert clean_model_markdown("") == ""
