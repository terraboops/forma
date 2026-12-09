"""The flat channel's blank-detection decisions, as one named, enumerable set.

Every decision the flat channel makes about whether a mark on the page is a
place to write used to live inline in `flat.py` - a `continue` here, a
`return` there - each justified by a comment and measured once, on the day it
landed, and never again. There was no way to list them, to switch one off, or
to say which still paid for itself. This module is that list.

Each rule is gated in `flat.py` by `on(name)`. With every rule on, the channel
behaves exactly as it did before the rules were named (checked field for
field over all 120 corpus documents). With one switched off, the ablation
harness (`corpus/ablation_check.py`) re-measures the real-form corpus and
attributes the difference to that rule alone.

A rule here is a DECISION, not a mechanism. Geometry that only moves where an
answer is written (the anchor after an in-cell caption, the right-hand stretch
of a slot) is not listed: it changes where ink goes, not whether a blank
exists. Neither is the document-level prose refusal, which decides whether to
read a document at all and is measured by the corpus harness's "correctly
declined" count.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    name: str
    stage: str        # candidate | filter | placement | post
    effect: str       # add | drop | split | merge | order
    scope: str        # vector | both   (scan-only decisions live in _raster_rules)
    impl: str         # where the predicate lives in flat.py
    why: str          # the one-line reason it exists


RULES: dict[str, Rule] = {}


def _rule(name: str, stage: str, effect: str, scope: str, impl: str, why: str) -> None:
    if name in RULES:
        raise ValueError(f"rule {name!r} declared twice")
    RULES[name] = Rule(name, stage, effect, scope, impl, why)


# --- candidate generation: which marks on the page become candidate rules ---
_rule("heavy-band", "candidate", "drop", "vector", "FlatPdfChannel._rules",
      "a rule heavier than the page's own, spanning 90% of the paper, is a "
      "band between sections")
_rule("stroked-cell-floor", "candidate", "add", "vector", "FlatPdfChannel._rules",
      "a stroked rectangle's bottom edge is the line you write on")
_rule("shaded-cell", "candidate", "add", "vector", "FlatPdfChannel._rules",
      "a tinted box the size of a line of text is where the form wants an "
      "answer")
_rule("edge-to-edge-bar", "candidate", "drop", "vector", "FlatPdfChannel._rules",
      "a bar from paper edge to paper edge is design, not a line to write on")
_rule("cell-divider-cut", "candidate", "split", "vector",
      "FlatPdfChannel._cut_at_cell_dividers",
      "cut a rule where a divider starts or ends AT it")
_rule("grid-column-cut", "candidate", "split", "vector", "_grid_run",
      "cut an evenly ruled run of 3+ rules at the borders spanning it")
_rule("faint-rules-along", "candidate", "add", "scan",
      "scanprep.hairlines_along",
      "a rule below the per-pixel noise is still found when the scan is "
      "averaged along its length")
_rule("faint-dividers", "candidate", "split", "scan",
      "FlatPdfChannel._split_at_verticals",
      "a grey hairline divider a global threshold drops still cuts a scanned "
      "row into its cells")
_rule("caption-split", "candidate", "split", "both",
      "FlatPdfChannel._split_at_captions",
      "one rule with several captions and no divider is cut where each "
      "caption begins")
_rule("tall-caption-band", "candidate", "split", "both",
      "FlatPdfChannel._split_at_captions",
      "a tall cell's captions 32-45 pt up still split its row, when the usual "
      "band finds none")
_rule("nearest-caption-line", "candidate", "split", "both",
      "FlatPdfChannel._split_at_captions",
      "when the caption band holds two lines, retry the split on the line "
      "nearest the rule")
_rule("stacked-row-cuts", "candidate", "split", "both",
      "FlatPdfChannel._split_at_captions",
      "a rule directly under a caption-split rule, same width and nothing "
      "printed between, takes the same cuts")
_rule("split-caption-not-heading", "filter", "order", "both",
      "FlatPdfChannel.resolve",
      "a piece cut at its captions or abutting another cell on its line is a "
      "cell, so capitals there do not make it a section heading")
_rule("inline-caption-split", "candidate", "split", "both",
      "FlatPdfChannel._split_at_inline_captions",
      "a caption standing on a rule after 60pt of empty rule, with 30pt left "
      "after it, starts a new cell")
_rule("stacked-row-scan-tolerance", "candidate", "split", "both",
      "FlatPdfChannel._split_at_captions",
      "stacked rows on a scan take the cut when the rules overlap by 90% and "
      "a word blocks only if it stands over the rule")
_rule("rule-ink-token", "candidate", "drop", "scan",
      "_is_rule_ink",
      "an OCR token made only of dashes and underscores is a rule read as "
      "text, not a word")
_rule("leader-not-divider", "filter", "order", "both",
      "FlatPdfChannel.resolve",
      "a rule with a dotted leader running into it is an amount box, not a "
      "section divider")
_rule("double-rule-not-text", "candidate", "add", "scan",
      "FlatPdfChannel._looks_like_text_row",
      "a parallel rule a few pixels away is not the bodies of letters: a "
      "double underline is two rules, not a text row")
_rule("baseline-above-floor", "placement", "order", "both",
      "FlatPdfChannel._anchor_for",
      "a value written after an in-cell caption never sits below the cell's "
      "floor")
_rule("twin-line", "candidate", "merge", "both", "_without_covered",
      "one field drawn as two rules within 9pt keeps the upper line")
_rule("covered-fragment", "candidate", "merge", "both", "_without_covered",
      "one printed line, one rule: the shorter overlapping fragment survives")
_rule("underscore-blanks", "candidate", "add", "both",
      "FlatPdfChannel._underscore_slots",
      "a run of underscores typed into the text is a blank")

# --- per-rule filters: which candidates are not places to write -------------
_rule("narrowest-first", "filter", "order", "both", "FlatPdfChannel.resolve",
      "place cells before the row rule beneath them, so the cell wins overlaps")
_rule("occupied", "filter", "drop", "both", "FlatPdfChannel._is_occupied",
      "a rule with text on it is underlined text, not a blank")
_rule("section-divider", "filter", "drop", "both",
      "FlatPdfChannel._is_section_divider",
      "a rule under a heading, a Part number or a statute line divides sections")
_rule("paragraph-rule", "filter", "drop", "both",
      "FlatPdfChannel._is_paragraph_rule",
      "a rule under a sentence belongs to the sentence")
_rule("cell-top", "filter", "drop", "both", "FlatPdfChannel._is_cell_top",
      "you write on a cell's floor, not its lid")
_rule("stop-at-next-cell", "filter", "order", "both", "FlatPdfChannel.resolve",
      "a slot's stretch stops where the next rule on its line starts")
_rule("caption-stops-stretch", "filter", "order", "both",
      "FlatPdfChannel._unruled_cell",
      "a slot's stretch stops at a caption past its rule's end, and that "
      "captioned, unruled cell is offered as its own blank")
_rule("caption-fills-cell", "filter", "drop", "both",
      "FlatPdfChannel._caption_fills_cell",
      "a cell whose caption leaves under 30pt free is not a blank")
_rule("tick-inside-cell", "filter", "drop", "both",
      "FlatPdfChannel._tick_inside_cell",
      "a cell holding a tick box is answered by ticking")
_rule("tick-at-left-edge", "filter", "drop", "both",
      "FlatPdfChannel._tick_at_left_edge",
      "a line with a tick box against its left edge belongs to the tick")

# --- placement: whether a surviving blank may occupy its paper ---------------
_rule("margin", "placement", "drop", "both", "FlatPdfChannel._in_margin",
      "nothing is written within 14pt of the top or bottom of the page")
_rule("same-position", "placement", "drop", "both", "FlatPdfChannel.resolve.add",
      "a blank already placed at this exact position is not a second blank")
_rule("shared-paper", "placement", "drop", "both", "FlatPdfChannel.resolve.add",
      "two blanks on one line may not overlap by more than a quarter")

# --- post: judgements that need the whole page -----------------------------
_rule("instruction-page", "post", "drop", "vector", "FlatPdfChannel.resolve",
      "a page with far more words per blank than its own document's form "
      "pages is instructions, not questions")
_rule("stacked-not-banner", "post", "order", "both", "FlatPdfChannel.resolve",
      "table rows cut from their caption row are cells, not a heading band")
_rule("banner-needs-stacking", "post", "order", "both", "FlatPdfChannel.resolve",
      "a banner's rules overlap one another; cells side by side sharing a "
      "caption are a row")
_rule("banner", "post", "drop", "both", "FlatPdfChannel.resolve",
      "3+ rules stacked in a line and a half, one caption, half the page wide, "
      "is a heading band")


_OFF: set[str] = set()


def on(name: str) -> bool:
    """Is this rule in force? An unknown name is an error, not a default.

    A typo that silently read as "on" would make a rule impossible to ablate
    while every table reported it as measured.
    """
    if name not in RULES:
        raise KeyError(f"no such flat-channel rule: {name!r}")
    return name not in _OFF


@contextmanager
def disabled(*names: str):
    """Switch rules off for the duration - the ablation harness's lever."""
    for n in names:
        if n not in RULES:
            raise KeyError(f"no such flat-channel rule: {n!r}")
    before = set(_OFF)
    _OFF.update(names)
    try:
        yield
    finally:
        _OFF.clear()
        _OFF.update(before)


def names() -> list[str]:
    return list(RULES)
