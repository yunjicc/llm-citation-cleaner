"""Unit cases: each pair shows what v1 (baseline) did and what v2 must do.
Product and site names are fictional."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from citation_cleaner import (  # noqa: E402
    prepare_v2, strip_citations_v1, strip_citations_v2, url_kind,
)


def squash(s: str) -> str:
    return " ".join(s.split())


# ── must be removed: citation cards ──────────────────────────────────────────
REMOVE = [
    ("sentence end + newline",
     "The weight differs. [Best foldable phones of 2026 - TechSite](https://a.example/c)\n- next bullet"),
    ("list of sources",
     "Sentence ends. [Review of the year](http://a.example), [Hands-on notes](http://b.example)\nnext"),
    ("link fills the whole line",
     "text\n\n[Nova Fold 3 - Wiki](https://wiki.example/x)\n\ntext"),
    ("glued to a word, followed by another link",
     "great surfaces[Foldable test 2026: the best devices](http://a.example)[Worth it?](http://b.example)\n"),
    ("table cell with text before the link",
     "| Weight | 201g [Nova Fold 3 Teardown](http://a.example) |\n| Depth | 8.9mm |"),
    ("image link",
     "![Nova Fold 3](https://img.example/x.png) text continues"),
    ("empty display text",
     "text [](https://a.example) continues"),
]


@pytest.mark.parametrize("name,src", REMOVE, ids=[r[0] for r in REMOVE])
def test_citations_are_removed(name, src):
    trace = []
    strip_citations_v2(src, trace)
    assert trace and all(t.decision == "citation" for t in trace)


# ── must be kept: links that are part of the sentence ────────────────────────
KEEP = [
    ("mid-sentence (IT)",
     "ti consiglio di visitare il [Nova Shop Online](https://a.example) dove potrai configurare.",
     "Nova Shop Online"),
    ("mid-sentence (AR)",
     "يقدم [Orbit Flip 2026](https://a.example) تجربة بصرية متميزة",
     "Orbit Flip 2026"),
    ("subject at line head (TH)",
     "- [Orbit Flip Ultra](https://a.example) เป็นมือถือจอพับ",
     "Orbit Flip Ultra"),
    ("object + full stop",
     "watch the walkthrough on the [Video Guide](http://a.example).\n\n * next",
     "Video Guide"),
    ("Korean particle follows",
     "1. [Nova 공식 웹사이트](https://a.example)에서 사양 확인",
     "Nova 공식 웹사이트"),
    ("Japanese particle follows",
     "[Nova Duo](https://a.example)は、折りたたみ大画面が特徴です",
     "Nova Duo"),
    ("brand list in a sentence",
     "carriers like [Telco A](http://a.example), [Telco B](http://b.example), and [Telco C](http://c.example) offer deals",
     "Telco A"),
    ("relative in-page product chip",
     "**[Nova Fold 3](/search?ibp=shop&prds=x) / [Orbit Flip](/search?ibp=shop&prds=y)**: traditionally known",
     "Nova Fold 3"),
    ("product name filling a table cell",
     "| [Nova Fold 3](http://a.example)| [Orbit Flip](http://b.example)|",
     "Orbit Flip"),
    ("nested link inside a shopping chip",
     "[[Orbit Flip Ultra](https://shop.example/p)](/search?ibp=shop&prds=z) is a strong pick",
     "Orbit Flip Ultra"),
]


@pytest.mark.parametrize("name,src,expected", KEEP, ids=[k[0] for k in KEEP])
def test_inline_text_is_kept(name, src, expected):
    v1, v2 = strip_citations_v1(src), strip_citations_v2(src)
    assert expected in v2
    assert expected not in v1, "baseline should have lost this text (that is the bug)"
    assert "http" not in v2 and "](" not in v2


# ── baseline regex bugs fixed by the scanner ─────────────────────────────────
def test_escaped_paren_in_url_leaves_no_residue():
    src = "Done. [Nova Fold 3 - Wiki](https://wiki.example/Fold_3_(2024\\)%20%7C)\nnext"
    assert "%7C" in strip_citations_v1(src)                  # v1 cuts the URL early
    assert squash(strip_citations_v2(src)) == "Done. next"


def test_escaped_brackets_in_title_are_not_left_as_body():
    src = "Done. [\\[Launch event 2026\\] A first look at Nova Fold 3 - Newsroom](https://n.example)\nnext"
    assert "Nova Fold 3" in strip_citations_v1(src)          # v1 leaks the title -> false mention
    assert "Nova Fold 3" not in strip_citations_v2(src)


def test_url_kinds():
    assert url_kind("") == "empty"
    assert url_kind("#sec") == "anchor"
    assert url_kind("/search?ibp=shop&prds=1") == "relative"
    assert url_kind("https://search.example.com/search?q=x&prds=1") == "shop"
    assert url_kind("/search?q=product&prds=1") == "source_chip"
    assert url_kind("/goto?url=abc") == "absolute"
    assert url_kind("data:image/png;base64,AAA") == "data"


def test_idempotent_with_baseline():
    """Downstream still runs the v1 cleaner; v1(v2(x)) must equal v2(x)."""
    for _, src in REMOVE:
        v2 = strip_citations_v2(src)
        assert squash(strip_citations_v1(v2)) == squash(v2)


def test_prepare_normalizes():
    assert prepare_v2("ＮＯＶＡ [Fold 3](https://a.example) rocks") == "nova  fold 3  rocks"
