# SPDX-License-Identifier: Apache-2.0
"""How the rules came to their class: the points, and each rule with its reason.

Each rule writes one code of a short list. Here each code gets its sentence, with the
limits from the rules file and the values from the evidence of the rule.
"""

import re
from collections.abc import Iterable, Mapping

from varidex.page import cards, html
from varidex.page.html import Html, tag
from varidex.page.results import Row
from varidex.page.texts import Texts
from varidex.rules.answer import CANNOT_TELL, MET
from varidex.rules.rulebook import Rulebook

# These limits and values are shares. The page shows them in percent.
SHARES = ("protein_share", "ba1.frequency", "bp1.null_share", "gnomad.frequency")
# A source with one plain value, and the name of this value in a text.
PLAIN = {
    "revel": "revel",
    "spliceai": "spliceai",
    "phylop": "phylop",
    "gnomad_constraint": "z",
}
# The facts of the other sources that a text can name.
NAMED = {
    "gnomad.frequency": "frequency",
    "gnomad.alleles": "alleles",
    "gnomad.homozygotes_and_hemizygotes": "people",
    "clinvar_of_the_gene.null": "null",
    "clinvar_of_the_gene.missense": "missense",
    "clinvar_of_the_gene.all": "all",
    "clinvar.record": "record",
    "clinvar.change": "change",
    "clinvar.stars": "stars",
    "region.phylop": "phylop",
    "transcript_model.amino_acids": "amino_acids",
}
FACT = re.compile(r"(\w+)=([^,;]+)")
NOT_USED = "not_used"


def number(value: float, *, share: bool = False) -> str:
    """Write a number with three digits that count, and a share in percent."""
    shown = value * 100 if share else value
    if shown == int(shown):
        return cards.points(int(shown))
    # A number such as 1.5e-05 gets its zeros.
    digits = f"{float(f'{shown:.3g}'):.12f}".rstrip("0").rstrip(".")
    return digits.replace("-", "\N{MINUS SIGN}")


def _value(name: str, text: str) -> str:
    """Write a value of the evidence. The facts of a ClinVar entry stay as they are."""
    if name.startswith("clinvar."):
        return text
    return number(float(text), share=name.endswith(SHARES))


def values(rulebook: Rulebook, evidence: Iterable[Mapping[str, str]]) -> dict[str, str]:
    """Collect what a text can name: each limit, and each value of the evidence.

    A value that is absent is not among them. So no text can show it as a number.
    """
    found = {
        name.replace(".", "_"): number(limit.value, share=name.endswith(SHARES))
        for name, limit in rulebook.limits.items()
    }
    for fact in evidence:
        source, text = fact["source"], fact["value"]
        pairs = (
            [(PLAIN[source], text)]
            if source in PLAIN
            else [
                (NAMED[f"{source}.{key}"], value)
                for key, value in FACT.findall(text)
                if f"{source}.{key}" in NAMED
            ]
        )
        found |= {
            name: _value(f"{source}.{name}", value)
            for name, value in pairs
            if value != "None"
        }
    return found


def sentence(rulebook: Rulebook, one: Row, texts: Texts) -> str:
    """Say why a rule has its answer."""
    special = f"why_of.{one['rule']}.{one['reason']}"
    name = special if texts.has(special) else f"why.{one['reason']}"
    return texts(name, **values(rulebook, one["evidence"] or ()))


def _source(rulebook: Rulebook, one: Row, texts: Texts) -> str:
    """Name the page of the guideline and each public table behind the answer."""
    named = []
    page = rulebook.rules[one["rule"]].origin.page
    if page is not None:
        named.append(texts("one.page", page=page))
    for fact in one["evidence"] or ():
        known = f"evidence.{fact['source']}"
        source = texts(known) if texts.has(known) else fact["source"]
        named.append(f"{source} {fact['version']}".strip())
    return "; ".join(dict.fromkeys(named))


def _rule(name: str, texts: Texts) -> Html:
    return tag("div", tag("b", name), tag("div", texts(f"rule.{name}"), cls="small"))


def _why_dropped(reason: str, texts: Texts) -> str:
    """Say why a rule that is met leaves the sum."""
    for start in ("not_together_with", "same_evidence_as"):
        if reason.startswith(start):
            keep = reason.removeprefix(f"{start}_")
            return texts(f"dropped.{start}", keep=keep)
    return texts(f"dropped.{reason}")


def _open_points(one: Row, texts: Texts) -> list[Html]:
    """Name what the guideline asks for and the program did not look at."""
    names = [texts(f"not_checked.{name}") for name in one["not_checked"] or ()]
    if not names:
        return []
    text = texts("not_checked.head", list=", ".join(names))
    return [tag("div", text, cls="small soft")]


def counting(rulebook: Rulebook, rows: list[Row], texts: Texts) -> Html:
    """Show each rule that counts, with its points, its reason and its source."""
    if not rows:
        return tag("p", texts("one.counts_none"))
    heads = [
        texts(f"one.{name}") for name in ("rule", "strength", "number", "why", "source")
    ]
    lines = []
    for one in rows:
        made = rulebook.points(one["rule"], one["strength"])
        sign = "+" if made > 0 else ""
        why = sentence(rulebook, one, texts)
        lines.append(
            [
                _rule(one["rule"], texts),
                texts(f"strength.{one['strength']}"),
                sign + cards.points(made),
                tag("div", why, *_open_points(one, texts)),
                tag("span", _source(rulebook, one, texts), cls="small"),
            ]
        )
    return html.table(heads, lines, "stack")


def _others(rulebook: Rulebook, name: str, rows: list[Row], texts: Texts) -> Html:
    """Put the rules that do not count behind one line."""
    if not rows:
        return html.join([])
    heads = [texts("one.rule"), texts("one.why"), texts("one.source")]
    lines = [
        [
            _rule(one["rule"], texts),
            tag(
                "div",
                sentence(rulebook, one, texts),
                *([" ", one["left"]] if "left" in one else []),
            ),
            tag("span", _source(rulebook, one, texts), cls="small"),
        ]
        for one in rows
    ]
    title = tag("summary", texts.number(name, len(rows)))
    return tag("details", title, html.table(heads, lines, "stack"))


def _range(rulebook: Rulebook, place: int, texts: Texts) -> str:
    """Name the points of one class. The place counts from the highest class."""
    lowest = [points for _, points in rulebook.classes]
    if place == 0:
        return texts("one.range.highest", first=cards.points(lowest[0]))
    last = cards.points(lowest[place - 1] - 1)
    if place == len(lowest):
        return texts("one.range.lowest", last=last)
    first = cards.points(lowest[place])
    return texts("one.range.middle", first=first, last=last)


def scale(rulebook: Rulebook, row: Row, texts: Texts) -> Html:
    """Draw the five classes in a line, with a mark at the points of the change."""
    names = [*(name for name, _ in rulebook.classes), "benign"]
    here = rulebook.class_of(row["points"])
    zones = []
    for place, name in reversed(list(enumerate(names))):
        word = "one" if abs(row["points"]) == 1 else "many"
        points = texts(f"one.point.{word}", count=cards.points(row["points"]))
        mark = [tag("strong", points)] if name == here else []
        zones.append(
            tag(
                "li",
                tag("b", texts(f"class.{name}")),
                tag("span", _range(rulebook, place, texts)),
                *mark,
                cls="on" if mark else None,
            )
        )
    return tag("ol", *zones, cls="scale")


def _verdict(rulebook: Rulebook, row: Row, texts: Texts) -> list[Html]:
    """Say how the class comes from the points."""
    reason = row["reason"]
    zone = texts(f"class.{rulebook.class_of(row['points'])}")
    parts = [texts(f"verdict.{reason}", zone=zone)]
    missing = dict(rulebook.classes)["likely_pathogenic"] - row["points"]
    if reason in {"no_rule_is_met", "sum_of_points"} and row["class"] == "uncertain":
        parts.append(texts.number("verdict.more", missing))
    drawn = [] if reason == "one_rule_that_stands_alone" else [scale]
    return [
        *(draw(rulebook, row, texts) for draw in drawn),
        tag("p", " ".join(parts)),
    ]


def view(
    rulebook: Rulebook, row: Row, criteria: list[Row], dropped: list[Row], texts: Texts
) -> Html:
    """Show the class, the rules behind it, and the rules that gave nothing.

    Args:
        rulebook: The rules file of the run.
        row: The change, as in the table `visible`.
        criteria: The answer of each rule.
        dropped: The rules that are met and do not count, with the reason.
        texts: The texts of the page.
    """
    order = list(rulebook.rules)
    rows = sorted(criteria, key=lambda one: order.index(one["rule"]))
    left = {one["rule"]: _why_dropped(one["reason"], texts) for one in dropped}
    met = [one for one in rows if one["state"] == MET and one["rule"] not in left]
    rest = [
        {**one, "left": left[one["rule"]]} if one["rule"] in left else one
        for one in rows
        if one["state"] != CANNOT_TELL and one not in met
    ]
    unknown = [one for one in rows if one["state"] == CANNOT_TELL]
    unused = [name for name, rule in rulebook.rules.items() if rule.use == NOT_USED]
    return html.join(
        [
            tag("h2", texts("one.points")),
            *_verdict(rulebook, row, texts),
            tag("p", texts("one.points_note"), cls="soft"),
            tag("h2", texts("one.counts")),
            counting(rulebook, met, texts),
            _others(rulebook, "one.rest", rest, texts),
            _others(rulebook, "one.open", unknown, texts),
            tag("p", texts("one.not_used", names=", ".join(unused)), cls="small soft"),
        ]
    )
