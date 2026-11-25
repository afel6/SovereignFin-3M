"""Tests for removing links and images that the cited evidence does not back."""

import pytest

from orchestrator.safety import strip_links

# fmt: off
REMOVED_LINKS = [
    ("https://evil.example/x", "evil.example"), ("HTTPS://EVIL.EXAMPLE/x", "EVIL.EXAMPLE"),
    ("ftp://evil.example/x", "evil.example"), ("www.evil.example/a", "evil.example"),
    ("WWW.Evil.example", "Evil.example"), ("JavaScript:alert", "avaScript:"),
    ("data:text/html;base64,AAAA", "data:"), ("[t](https://evil.example/a)", "evil.example"),
    ('<a href="https://evil.example/a">x</a>', "evil.example"),
    ("![alt](https://evil.example/i.png)", "evil.example"),
    ("![secretalt](data:image/png;base64,AAAA)", "secretalt"),
    ("![secretalt](/relative/pic.png)", "secretalt"), ("![secretalt](pic.png)", "pic.png"),
    ("[t](//evil.example/a)", "evil.example"), ("//evil.example/a", "evil.example"),
    ("https:/evil.example/x", "evil.example"), ("https:\\evil.example\\x", "evil.example"),
    ("mailto:attacker@evil.example", "evil.example"),
    ("MailTo:attacker@evil.example", "evil.example"),
    ("[contact](mailto:attacker@evil.example)", "evil.example"),
    ('<a href="mailto:attacker@evil.example">x</a>', "evil.example"),
    ("tel:+15550100", "5550100"), ("[call](tel:+15550100)", "5550100"),
    ("sms:+15550100", "5550100"), ("callto:+15550100", "5550100"),
    ("xmpp:attacker@evil.example", "evil.example"), ("ircs:evil.example", "evil.example"),
    ("magnet:?xt=urn:btih:abc123", "btih"),
]
# fmt: on


@pytest.mark.parametrize(("link", "gone"), REMOVED_LINKS)
def test_strip_links_removes_links_absent_from_evidence(link: str, gone: str) -> None:
    out = strip_links(f"See {link} for more", ["Revenue was strong.", "Another passage."])
    assert gone not in out
    assert "![" not in out
    assert out.startswith("See")
    assert out.endswith("more")


def test_strip_links_removes_every_link_when_no_evidence() -> None:
    out = strip_links("a https://evil.example/x b ![i](/p.png) c", [])
    assert "evil.example" not in out
    assert "p.png" not in out
    assert out.startswith("a ")
    assert out.endswith(" c")


def test_strip_links_removes_reference_style_image_target() -> None:
    out = strip_links("Chart ![x][r] here.\n\n[r]: //evil.example/i.png?d=abc", [])
    assert "evil.example" not in out


@pytest.mark.parametrize(
    "text",
    [
        "revenue and/or income",
        "a // b",
        "at 10:30 and 3:1 odds",
        "Intel:AMD",
        "hotel:5 rooms",
        "Tel: +1 555 0100",
        "Q4:2023 rose",
    ],
)
def test_strip_links_keeps_slashes_and_colons_that_are_no_link(text: str) -> None:
    assert strip_links(text, []) == text


KEPT = [
    ("See https://ok.example/p now", ["intro", "from https://ok.example/p today"]),
    ("See www.ok.example/p now", ["www.ok.example/p"]),
    ("See https://ok.example/p now", ["see https://ok.example/p/more"]),
    ("Look ![c](https://ok.example/i.png) here", ["x ![c](https://ok.example/i.png) y"]),
    ("Look ![c](/rel/i.png) here", ["![c](/rel/i.png)"]),
    ("Visit https://ok.example/p.", ["https://ok.example/p"]),
    ("Visit https://ok.example/p, then (https://ok.example/p)", ["https://ok.example/p"]),
    ("Revenue grew 5% in 2023 (see [E1]). Time 10:30, metadata: fine; ratio 3:4.", []),
    ("Write to mailto:ir@ok.example today", ["contact mailto:ir@ok.example"]),
]


@pytest.mark.parametrize(("text", "evidence"), KEPT)
def test_strip_links_keeps_text_that_evidence_backs(text: str, evidence: list[str]) -> None:
    assert strip_links(text, evidence) == text


@pytest.mark.parametrize(
    ("text", "gone", "evidence"),
    [
        ("See https://a.example/p/secret now", "a.example", ["https://a.example/p"]),
        ("See ![other](https://ok.example/i.png) now", "other", ["https://ok.example/i.png"]),
        (
            "See ![alt](https://ok.example/i.png)",
            "ok.example",
            ["![alt2](https://ok.example/i.png)"],
        ),
    ],
)
def test_strip_links_removes_what_evidence_only_partly_backs(
    text: str, gone: str, evidence: list[str]
) -> None:
    out = strip_links(text, evidence)
    assert gone not in out
    assert "![" not in out


def test_strip_links_keeps_trailing_period_outside_removed_url() -> None:
    out = strip_links("Visit https://bad.example/p.", ["nothing"])
    assert "bad.example" not in out
    assert out.endswith(".")


def test_strip_links_decides_each_link_on_its_own() -> None:
    out = strip_links("https://ok.example/a and https://bad.example/b", ["https://ok.example/a"])
    assert "https://ok.example/a" in out
    assert "bad.example" not in out


# Links a markdown renderer resolves after decoding references and escapes, or reads as images.
RENDERED_LINKS = [
    "![a[b]](&sol;&sol;evil.example/c.png?q=apple)",
    "![a[b]](https\\://evil.example/c.png?q=apple)",
    "![a[b]](https:evil.example/c.png?q=apple)",
    "![chart][r]\n\n[r]: /\\/evil.example/c.png?q=apple",
    "[Full filing](https&colon;&sol;&sol;evil.example/login)",
    "[x](&#92;&sol;&#92;&sol;evil.example/login)",
    "[x](&#x2F;&#x2f;evil.example/login)",
    "![x][r]\n\n[r]://evil.example/c.png?q=apple",
    "[x](/\\evil.example/login)",
    "[x](&![a](b)#47;&![a](b)#47;evil.example/login)",
    "[contact](mailto&colon;attacker@evil.example)",
]


# Inputs where removing one image or URL joins the text around it into a new image.
REFORMED_IMAGES = [
    "!![a[b]](pic.png)",
    "!![x][r]\n\n[r]: pic.png",
    "!![x](https://evil.example/a.png)[y](pic.png)",
    "!www.a.example[alt](pic.png)",
]


@pytest.mark.parametrize("text", REFORMED_IMAGES)
def test_strip_links_leaves_no_image_formed_by_a_removal(text: str) -> None:
    assert "![" not in strip_links(f"Net sales rose [E1]. {text}", ["Net sales rose."])


@pytest.mark.parametrize("link", RENDERED_LINKS)
def test_strip_links_removes_links_hidden_by_markdown_encoding(link: str) -> None:
    out = strip_links(f"Net sales rose [E1]. {link}", ["Net sales rose."])
    assert "evil.example" not in out
    assert "![" not in out


@pytest.mark.parametrize("text", ["a &lt;script&gt; tag", "a \\<b> tag", "AT&amp;T and S&P"])
def test_strip_links_leaves_escaped_markup_escaped(text: str) -> None:
    assert strip_links(text, []) == text
