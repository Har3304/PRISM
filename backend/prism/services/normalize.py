"""Watcher helpers: strip navigation noise, split into passages, extract pricing facts.

Pure functions - no database, no network. Imported content is untrusted: parsing is bounded
(size is limited by the API; passage count and length are capped here) and nothing is executed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

NORMALIZER_VERSION = "1"
MAX_PASSAGES = 2000
MAX_PASSAGE_CHARS = 2000

NOISE_TAGS = {"nav", "footer", "header", "aside", "form"}
DROP_TAGS = {"script", "style", "noscript", "template", "svg", "iframe", "object"}
BLOCK_TAGS = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "main",
              "blockquote", "pre", "table", "ul", "ol", "dd", "dt", "br", "title"} | NOISE_TAGS
CELL_TAGS = {"td", "th"}
BOILERPLATE = re.compile(
    r"(©|\(c\)\s*\d{4}|copyright\s+\d{4}|all rights reserved|cookie (policy|settings|preferences)|"
    r"privacy policy|terms of (service|use)|follow us on|subscribe to our newsletter)",
    re.I,
)

CURRENCY = {"$": "USD", "usd": "USD", "us$": "USD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "₹": "INR", "inr": "INR"}
PERIOD = {"month": "month", "monthly": "month", "mo": "month", "year": "year", "yearly": "year", "yr": "year",
          "annum": "year", "annually": "year", "quarter": "quarter", "quarterly": "quarter"}
MONTHS_PER = {"month": 1, "quarter": 3, "year": 12}
UNIT = {"seat": "seat", "user": "seat", "member": "seat", "editor": "seat", "license": "seat", "licence": "seat"}

_PRICE = re.compile(
    r"(?P<cur>US\$|\$|€|£|₹|USD|EUR|GBP|INR)\s*(?P<amt>\d{1,7}(?:,\d{3})*(?:\.\d{1,4})?)\s*"
    r"(?:per|/|a|an|each)\s*(?P<unit>seat|user|member|editor|licen[sc]e)\s*"
    r"(?:,|\s)*(?:per|/|a|billed)?\s*(?P<period>monthly|month|mo|yearly|year|yr|annum|annually|quarterly|quarter)\b",
    re.I,
)
_ANY_PRICE = re.compile(r"(US\$|\$|€|£|₹|USD|EUR|GBP|INR)\s*\d", re.I)
_PLAN_BEFORE = re.compile(
    r"([A-Za-z][A-Za-z0-9+]*)\s+(?:plan|tier|edition)\b(?:\s+(?:costs?|is|are|at|for|now|from|priced|starts?))*[^A-Za-z0-9]*$", re.I
)
_LEADING = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+]*(?:\s+[A-Za-z0-9+]+){0,2})\s*(?:plan|tier|edition)?\s*[:|\-–—]*\s*$", re.I)


@dataclass(frozen=True)
class Passage:
    i: int
    text: str
    region: str  # content | noise

    def as_dict(self) -> dict:
        return {"i": self.i, "text": self.text, "region": self.region}


@dataclass(frozen=True)
class PriceFact:
    plan: str
    currency: str
    amount: Decimal
    billing_unit: str
    billing_period: str
    passage_index: int

    @property
    def monthly_amount(self) -> Decimal:
        """Amount normalized to one month. Exact Decimal division; never rounded here."""
        return self.amount / Decimal(MONTHS_PER[self.billing_period])


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._buf: list[str] = []
        self._noise = 0
        self._drop = 0

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip(" |")
        self._buf = []
        if text:
            self.blocks.append((text, "noise" if self._noise else "content"))

    def handle_starttag(self, tag, attrs):
        if tag in DROP_TAGS:
            self._drop += 1
            return
        if tag in BLOCK_TAGS:
            self._flush()
        if tag in NOISE_TAGS:
            self._noise += 1
        if tag in CELL_TAGS and self._buf and "".join(self._buf).strip():
            self._buf.append(" | ")

    def handle_endtag(self, tag):
        if tag in DROP_TAGS:
            self._drop = max(0, self._drop - 1)
            return
        if tag in BLOCK_TAGS:
            self._flush()
        if tag in NOISE_TAGS:
            self._noise = max(0, self._noise - 1)

    def handle_data(self, data):
        if not self._drop:
            self._buf.append(data)

    def close(self):
        super().close()
        self._flush()


def to_passages(content: str, content_type: str) -> list[Passage]:
    """Split a document into passages and tag navigation/boilerplate as noise (kept, not deleted)."""
    blocks: list[tuple[str, str]]
    if content_type == "html":
        parser = _Extractor()
        parser.feed(content)
        parser.close()
        blocks = parser.blocks
    else:
        blocks = [(re.sub(r"[ \t]+", " ", b).strip(), "content") for b in re.split(r"\n\s*\n|\r\n\s*\r\n|\n", content)]
        blocks = [b for b in blocks if b[0]]
    out: list[Passage] = []
    for text, region in blocks[:MAX_PASSAGES]:
        if region == "content" and BOILERPLATE.search(text) and not _ANY_PRICE.search(text):
            region = "noise"
        out.append(Passage(len(out), text[:MAX_PASSAGE_CHARS], region))
    return out


def _plan_for(prefix: str) -> str | None:
    prefix = prefix.strip()
    m = _PLAN_BEFORE.search(prefix)
    if m:
        return m.group(1).strip()
    m = _LEADING.match(prefix)
    if m:
        return m.group(1).strip()
    return None


def extract_facts(passages: list[Passage]) -> tuple[list[PriceFact], list[dict]]:
    """Return (facts, rejected). A price mention that cannot be parsed unambiguously is rejected with a reason
    rather than guessed; a human can add a correction later."""
    facts: list[PriceFact] = []
    rejected: list[dict] = []
    seen: dict[str, PriceFact] = {}
    for p in passages:
        if p.region != "content":
            continue
        matches = list(_PRICE.finditer(p.text))
        if not matches:
            if _ANY_PRICE.search(p.text):
                rejected.append({"passage": p.i, "text": p.text[:200], "reason": "price mention without a recognizable per-unit, per-period rate"})
            continue
        if len(matches) > 1:
            rejected.append({"passage": p.i, "text": p.text[:200], "reason": "several prices in one passage; plan scope ambiguous"})
            continue
        m = matches[0]
        plan = _plan_for(p.text[: m.start()])
        if not plan:
            rejected.append({"passage": p.i, "text": p.text[:200], "reason": "price found but plan name is ambiguous"})
            continue
        try:
            amount = Decimal(m.group("amt").replace(",", ""))
        except InvalidOperation:
            rejected.append({"passage": p.i, "text": p.text[:200], "reason": "amount is not a number"})
            continue
        fact = PriceFact(
            plan=plan.title() if plan.islower() else plan,
            currency=CURRENCY[m.group("cur").lower()],
            amount=amount,
            billing_unit=UNIT[m.group("unit").lower()],
            billing_period=PERIOD[m.group("period").lower()],
            passage_index=p.i,
        )
        key = fact.plan.lower()
        if key in seen:
            prev = seen[key]
            if (prev.amount, prev.currency, prev.billing_period) != (fact.amount, fact.currency, fact.billing_period):
                rejected.append({"passage": p.i, "text": p.text[:200], "reason": f"conflicting second price for plan '{fact.plan}'; first one kept"})
            continue
        seen[key] = fact
        facts.append(fact)
    return facts, rejected


def diff_passages(before: list[dict], after: list[dict]) -> list[dict]:
    """Passage-level diff. Each hunk keeps the before and after passages and whether it touches content."""
    import difflib

    a = [p["text"] for p in before]
    b = [p["text"] for p in after]
    hunks: list[dict] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        bp, ap = before[i1:i2], after[j1:j2]
        regions = {p["region"] for p in bp + ap}
        hunks.append({"op": op, "before": bp, "after": ap, "region": "noise" if regions == {"noise"} else "content"})
    return hunks
