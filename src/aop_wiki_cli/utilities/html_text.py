"""Render the AOP-Wiki's HTML fields as plain text."""

import html
import re

# A tag starts with '<' then a letter (or '/'): a literal '<' in prose is
# stored as &lt;, and once decoded it reads "p < 0.05", which this leaves be,
# so rendering already-plain text again is harmless.
_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
_BLOCK_TAG_RE = re.compile(r"</?(?:p|div|br|li|ul|ol|tr|table|h[1-6]|blockquote)\b[^<>]*>", re.I)
_LIST_ITEM_RE = re.compile(r"<li\b[^<>]*>", re.I)
# Comments, including the Word field codes pasted into some descriptions
# (<!--[if supportFields]> ... EndNote XML ... <![endif]-->), which are
# hidden on the wiki page; the visible citation sits outside them.
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def html_to_text(value) -> str:
    """Render an AOP-Wiki HTML field as plain text.

    The wiki stores descriptions, methods and author lists as HTML, often
    with inline style spans that carry no content. Block tags become line
    breaks and list items become "- " lines, so paragraphs and lists stay
    readable; every other tag is dropped (tags can split a word, e.g.
    "phos<span ...>phase", so they are removed without a space) and
    entities are decoded.
    """
    text = _LIST_ITEM_RE.sub("\n- ", _COMMENT_RE.sub("", (value or "").strip()))
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = html.unescape(_TAG_RE.sub("", text)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    # An item whose text sits in its own block (<li><p>…) keeps the text on
    # its "- " line, and a list's items stay on consecutive lines.
    text = re.sub(r"(?m)^-\n+(?=\S)", "- ", text)
    return re.sub(r"(?m)^(- .*)\n\n(?=- )", r"\1\n", text)
