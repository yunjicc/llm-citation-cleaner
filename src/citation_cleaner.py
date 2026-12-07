"""
LLM answer citation cleaner — remove source citations, keep links that are part of the sentence.

Problem
-------
The baseline (v1) removed every markdown link *including its display text*:

    "The Nova [Fold 3](https://...) has a bright screen"  ->  "The Nova  has a bright screen"

Citation cards ("...end of sentence. [Best foldables of 2026 - TechSite](url)") should go,
but a link that is part of the sentence carries the very brand or model name we are trying
to detect. v2 decides per link, using the *context around the link* (not its wording,
which breaks across languages).

Decision order
--------------
0. URL kind     empty / anchor / relative (in-page product chip) / shop card -> keep text
                image link, data: URL, empty display text, source-chip URL    -> remove
1. Right context PROSE      text continues on the same line             -> keep*
                 NEXT_LINK  another link follows (a list of sources)     -> remove
                 TABLE      a table cell boundary `|`                    -> keep if the link
                                                                            fills the cell
                 PUNCT_END / LINE_END                                    -> decide by left
2. Left context  MID_WORD / MID_COMMA (sentence flows into link)         -> keep*
                 SENT_END / LINE_HEAD / AFTER_LINK                       -> remove
   * unless the display text looks like an article title (long, or contains " - ", " | ", "...")

This is a sanitized re-implementation for a portfolio. Product and site names are fictional.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ── character classes used by the context rules ──────────────────────────────
SENT_END_CH = set(".!?。！？؟…؛:;")
COMMA_CH = set(",،、，")
TRAIL_DECOR = " \t*_~`\"'“”‘’«»()[]{}「」『』<>•·-–—:"
BULLET_ONLY = re.compile(r"^[\s\-\*•>#·\d\.\)\|]*$")
PUNCT_RUN = re.compile(r"[\s.,;:!?)\]}%…、。，」』|*_~\-–—]+")
LINK_GAP = re.compile(r"[\s,;·•/&]*")   # what may sit between two links in a source list

TITLE_SEP = re.compile(r"\s[-–—|]\s|\.{3}|…")
PHRASE_MAXLEN = 40                     # longer display text reads as a title, not a phrase

BARE_URL = re.compile(r"https?://[^\s]+|www\.[^\s]+")
ABS_URL = re.compile(r"(?i)^(?:[a-z][a-z0-9+.\-]*:|//)")
SHOP_URL = re.compile(r"(?i)^https?://(?:www\.)?search\.example\.[a-z.]+/search\b\S*(?:\bibp=shop\b|\bprds=)")
SOURCE_CHIP_URL = re.compile(r"(?i)^(?:https?://(?:www\.)?search\.example\.[a-z.]+)?/search\?q=product&prds=")
REDIRECT_PATH = re.compile(r"(?i)^/goto(?:[/?]|$)")
# accessibility label that a search UI appends to product chips (one language shown)
UI_NOISE = re.compile(r"\s*Go to product viewer dialog for this item[.]?", re.I)

NOT_A_SOURCE = ("empty", "anchor", "relative", "shop")


@dataclass
class LinkTrace:
    start: int
    end: int
    display: str
    url_kind: str
    left: str
    right: str
    decision: str          # "inline" (keep text) or "citation" (remove)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Markdown link scanner — counts bracket depth and skips escapes
#    (the v1 regex `\[[^\]]*\]\([^)]*\)` breaks on `\)` and nested brackets)
# ─────────────────────────────────────────────────────────────────────────────
def _scan_url(text: str, open_paren: int) -> int:
    """Return the index after the closing `)` of a URL, or -1."""
    n, k, depth, first_close = len(text), open_paren + 1, 1, -1
    multiline = text.startswith("data:", k)          # inline SVG may contain newlines
    while k < n:
        ch = text[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "\n" and not multiline:
            break
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if first_close < 0:
                first_close = k
            if depth == 0:
                return k + 1
        k += 1
    # unbalanced: fall back to the first unescaped `)`
    return first_close + 1 if first_close >= 0 else -1


def iter_md_links(text: str):
    """Yield (start, end, display_start, display_end, is_image) left to right."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c != "[" and not (c == "!" and i + 1 < n and text[i + 1] == "["):
            i += 1
            continue
        start, img = i, c == "!"
        j = i + (2 if img else 1)
        disp_start, depth = j, 1
        while j < n and depth:
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            depth += ch == "["
            depth -= ch == "]"
            j += 1
        if depth or j >= n or text[j] != "(":
            i = start + 1
            continue
        end = _scan_url(text, j)
        if end < 0:
            i = start + 1
            continue
        yield start, end, disp_start, j - 1, img
        i = end


# ─────────────────────────────────────────────────────────────────────────────
# 2. Context classification
# ─────────────────────────────────────────────────────────────────────────────
def left_state(text: str, start: int, prev_end: int | None) -> str:
    if (prev_end is not None and prev_end <= start
            and LINK_GAP.fullmatch(text[prev_end:start])
            and "\n" not in text[prev_end:start]):
        return "AFTER_LINK"
    seg = text[text.rfind("\n", 0, start) + 1:start]
    if BULLET_ONLY.fullmatch(seg):
        return "LINE_HEAD"
    s = seg.rstrip(TRAIL_DECOR)
    if not s:
        return "LINE_HEAD"
    if s[-1] in SENT_END_CH:
        return "SENT_END"
    if s[-1] in COMMA_CH:
        return "MID_COMMA"
    return "MID_WORD"


def right_state(text: str, end: int) -> str:
    nl = text.find("\n", end)
    s = (text[end:] if nl < 0 else text[end:nl]).lstrip(" \t")
    if not s:
        return "LINE_END"
    if s[0] == "[":
        return "NEXT_LINK"
    if s[0] == "|":
        return "TABLE"
    m = PUNCT_RUN.match(s)
    if m and (m.end() == len(s) or s[m.end()] == "["):
        return "PUNCT_END"
    return "PROSE"


def looks_like_phrase(display: str) -> bool:
    """A short noun phrase (keep) rather than an article title (remove)."""
    d = UI_NOISE.sub("", display).strip()
    return bool(d) and len(d) <= PHRASE_MAXLEN and not TITLE_SEP.search(d)


def url_kind(url: str) -> str:
    u = url.strip()
    if u == "":
        return "empty"
    if u.startswith("#"):
        return "anchor"
    if u.lower().startswith("data:"):
        return "data"
    if SOURCE_CHIP_URL.match(u):
        return "source_chip"
    if SHOP_URL.match(u):
        return "shop"
    if ABS_URL.match(u) or REDIRECT_PATH.match(u):
        return "absolute"
    return "relative"


def classify(text: str, start: int, end: int, display: str, img: bool,
             prev_end: int | None, url: str) -> tuple[str, str, str]:
    """Return (decision, left, right). `url` has no default on purpose:
    an empty string means "no URL" and would silently flip the decision to inline."""
    L, R = left_state(text, start, prev_end), right_state(text, end)
    kind = url_kind(url)
    if img or not display.strip() or kind == "source_chip":
        return "citation", L, R
    if kind in NOT_A_SOURCE:
        return "inline", L, R
    if R == "TABLE":
        bol = text.rfind("\n", 0, start) + 1
        bar = text.rfind("|", bol, start)
        filled_cell = bar >= 0 and text[bar + 1:start].strip() == ""
        return ("inline" if filled_cell else "citation"), L, R
    if R == "PROSE":
        if L in ("SENT_END", "AFTER_LINK") and not looks_like_phrase(display):
            return "citation", L, R
        return "inline", L, R
    if R in ("PUNCT_END", "LINE_END") and L in ("MID_WORD", "MID_COMMA") \
            and looks_like_phrase(display):
        return "inline", L, R
    return "citation", L, R


# ─────────────────────────────────────────────────────────────────────────────
# 3. Removal
# ─────────────────────────────────────────────────────────────────────────────
def flatten_display(text: str) -> str:
    """Fold links nested *inside* a display text without context rules.
    A cut-out fragment always looks like a citation card (line start to line end),
    which would empty the outer link and drop the product name."""
    out, pos = [], 0
    for start, end, ds, de, img in iter_md_links(text):
        out.append(text[pos:start])
        out.append(" " if img else f" {flatten_display(text[ds:de])} ")
        pos = end
    out.append(text[pos:])
    return BARE_URL.sub(" ", "".join(out))


def strip_citations_v2(text: str, trace: list[LinkTrace] | None = None) -> str:
    """Remove citation links entirely; for inline links remove only the URL."""
    if not text:
        return ""
    out, pos, prev_end = [], 0, None
    for start, end, ds, de, img in iter_md_links(text):
        raw = text[ds:de]
        display = flatten_display(raw) if "](" in raw else raw
        url = text[de + 2:end - 1]
        decision, L, R = classify(text, start, end, display, img, prev_end, url)
        out.append(text[pos:start])
        out.append(" " if decision == "citation" else f" {UI_NOISE.sub('', display).strip()} ")
        if trace is not None:
            trace.append(LinkTrace(start, end, display.strip(), url_kind(url), L, R, decision))
        pos = prev_end = end
    out.append(text[pos:])
    return BARE_URL.sub(" ", "".join(out))


def prepare_v2(text: str) -> str:
    """Form used by the brand/model matcher: clean -> NFKC -> lowercase."""
    return unicodedata.normalize("NFKC", strip_citations_v2(text)).lower()


# ── baseline kept for comparison ─────────────────────────────────────────────
_MD_LINK_V1 = re.compile(r"!?\[[^\]]*\]\([^)]*\)")


def strip_citations_v1(text: str) -> str:
    if not text:
        return ""
    return BARE_URL.sub(" ", _MD_LINK_V1.sub(" ", text))


def prepare_v1(text: str) -> str:
    return unicodedata.normalize("NFKC", strip_citations_v1(text)).lower()
