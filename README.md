# LLM Answer Citation Cleaner

> **Removes source citations from generative-AI answers while keeping links that are part of the sentence, decided by the context around each link.**
> On ~150K real answers, the share of answers with at least one detected product model rose from **64.2% to 71.4%**, and **10.9%** of answers gained a model mention.

`Python` `hand-written scanner (no regex for links)` `pandas` `BigQuery` · Sep – Oct 2026 · [한국어](README.ko.md)

---

## 1. Problem

GEO (Generative Engine Optimization) monitoring counts **which brands and models appear in answers** from ChatGPT, Gemini, Google AI Mode and others.
Before matching, a preprocessing step removed source links. It removed every markdown link **including its display text**:

```
input   : The Nova [Fold 3](https://…) provides a smooth multitasking experience.
baseline: The Nova  provides a smooth multitasking experience.        ← model name lost
new     : The Nova Fold 3 provides a smooth multitasking experience.
```

Citation cards (an article title after a sentence) should go. But a **link inside the sentence** is the product the answer is talking about.
Google AI Mode and AI Overview render product chips and shopping cards as links, so the baseline dropped model names at scale.

The investigation also surfaced two bugs in the baseline regex:
- It stopped early at an escaped `\)` inside a URL and left fragments such as `%20%7C)` in the text.
- It failed on escaped brackets `\[ \]` in titles, so **article titles that should have been removed stayed in the text** and were counted as model mentions.

## 2. Approach — decide by context, not by wording

Guessing whether display text "looks like a title" breaks across languages (English, Korean, Japanese, Arabic, Thai and more across 20+ markets).
Instead, each link is classified by **where it sits and what surrounds it**.

```mermaid
flowchart TD
    A[Markdown link found<br/>bracket-depth and escape-aware scanner] --> B{URL kind}
    B -- "empty · anchor · relative product chip · shopping card" --> K[Keep display text]
    B -- "image · data: · empty display text · source chip" --> D[Remove entirely]
    B -- external URL --> C{Right context}
    C -- "PROSE<br/>text continues on the line" --> T{Left is sentence end<br/>or another link?}
    T -- no --> K
    T -- "yes, and title-like" --> D
    C -- "NEXT_LINK<br/>list of sources" --> D
    C -- "TABLE<br/>table cell" --> TC{Link fills the whole cell?}
    TC -- yes --> K
    TC -- no --> D
    C -- "LINE_END · PUNCT_END" --> L{Left context}
    L -- "MID_WORD · MID_COMMA<br/>and not title-like" --> K
    L -- "SENT_END · LINE_HEAD · AFTER_LINK" --> D
```

**Title-like**: longer than 40 characters, or containing a title separator such as ` - `, ` | ` or `…`.

## 3. Design decisions

**① A scanner instead of a regex**
`\[[^\]]*\]\([^)]*\)` does not understand nesting or escapes. The scanner counts bracket depth, skips `\)`,
and falls back to the first unescaped `)` when depth does not balance. Both baseline bugs disappeared.

**② Nested links are flattened without context rules**
In `[[product](retailer)](shopping card)`, the inner link seen on its own always looks like a full-line citation card.
Classifying it would empty the outer link's text and drop the product name. Nesting itself signals "rendered content", so the inner text is kept.

**③ Shipped as a new column, not a change to the shared matcher**
The brand matcher is shared by several pipelines and is tied to a BigQuery query that uses the same rule.
Changing it would silently change other results. The original column stays; matching reads a new `answer_text_nocite` column.
Two config files and four lines of code switched all four matching entry points at once.

## 4. Verification

The code was written with AI coding tools; nothing shipped before these checks passed.

| Step | Method |
|---|---|
| Unit cases | 7 must-remove, 10 must-keep and legacy-bug reproductions, baseline and new side by side |
| Full distribution | ~870K links tabulated by (left context × right context), keep-rate checked per cell |
| Manual review | 783 stratified samples (12 per URL kind × context combination) reviewed in a spreadsheet |
| Idempotence | Running the downstream baseline cleaner again must not change the output: 0 differences on 30K rows |
| Negative control | Claude answers rarely use markdown links, so their matches must not change: 0% changed |

While reviewing results I found two patterns the first rules missed (nested links, and an absolute-URL variant of shopping cards affecting ~20K links) and added them to the rules and tests.

## 5. Results (~150K answers, ~870K links)

| Metric | Baseline | New |
|---|---:|---:|
| Links removed as citations | 100% | 84.3% |
| Links whose display text was kept | 0% | 15.7% |
| Answers containing a client-brand keyword | 83.5% | **86.3%** |
| Answers with at least one model mention | 64.2% | **71.4%** |
| Average models per answer | 1.39 | **1.59** |

| Platform | Answers that gained a model mention |
|---|---:|
| Google AI Mode | **41.0%** |
| Google AI Overview | 19.1% |
| ChatGPT | 4.1% |
| Gemini | 2.0% |
| Claude | 0.0% (negative control) |

The 0.6% of answers that *lost* a model mention were **baseline bugs, not regressions**: in every case the baseline had broken on escaped brackets and left an article title in the text.

Throughput is about 1,800 rows per second (~80 seconds for 150K rows).

## 6. How I used AI

- **Me**: found the problem, directed the data investigation, designed the classification rules, defined review samples and the negative control, chose how to ship it
- **AI coding tools**: implemented the scanner and classifier, aggregation scripts, review spreadsheets
- **Verification**: every step in section 4; counter-examples from manual review went back into the rules and the tests

## 7. Run it

This repository is a **sanitized re-implementation** of production code. Product and site names are fictional.

```bash
pip install -r requirements.txt
python -m pytest -q        # 22 tests
python run_demo.py         # baseline vs new on 8 fictional answers
```

```
=== summary ===
answers: 8  links: 19
citation removed: 8  inline kept: 11
answers where v2 finds a model v1 missed: 5
answers where v1 found a model v2 drops: 1  (v1 leaking source titles)
```
