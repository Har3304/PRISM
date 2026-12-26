"""Unit tests for the pure normalizer, extractor and diff."""
from __future__ import annotations

from decimal import Decimal

import pytest

from prism.services.normalize import diff_passages, extract_facts, to_passages


def facts(text, kind="text"):
    f, r = extract_facts(to_passages(text, kind))
    return [(x.plan, x.currency, x.amount, x.billing_unit, x.billing_period) for x in f], r


@pytest.mark.parametrize("text,expected", [
    ("Team: $20 per seat per month", ("Team", "USD", Decimal("20"), "seat", "month")),
    ("Team - USD 20/seat/month", ("Team", "USD", Decimal("20"), "seat", "month")),
    ("Business plan: €1,200.50 per user per year", ("Business", "EUR", Decimal("1200.50"), "seat", "year")),
    ("Our Enterprise plan costs £99 per user monthly", ("Enterprise", "GBP", Decimal("99"), "seat", "month")),
    ("Pro | ₹800 per member / quarter", ("Pro", "INR", Decimal("800"), "seat", "quarter")),
    ("team: $0 per seat per month", ("Team", "USD", Decimal("0"), "seat", "month")),
])
def test_price_patterns(text, expected):
    got, rejected = facts(text)
    assert got == [expected] and rejected == []


def test_monthly_normalization_is_exact():
    f, _ = extract_facts(to_passages("Team: $100 per seat per year", "text"))
    assert f[0].monthly_amount * 12 == Decimal(100)


def test_noise_regions_and_boilerplate_are_tagged_not_dropped():
    html = "<nav>Home</nav><header>Banner</header><main><p>Team: $20 per seat per month</p><p>© 2026 Acme. All rights reserved.</p></main><footer>Footer $5</footer>"
    ps = to_passages(html, "html")
    assert [(p.text, p.region) for p in ps] == [("Home", "noise"), ("Banner", "noise"), ("Team: $20 per seat per month", "content"),
                                                ("© 2026 Acme. All rights reserved.", "noise"), ("Footer $5", "noise")]
    f, rejected = extract_facts(ps)
    assert len(f) == 1 and rejected == []  # a price inside the footer is not treated as a fact


def test_conflicting_second_price_for_a_plan_is_rejected():
    got, rejected = facts("Team: $20 per seat per month\n\nTeam: $22 per seat per month")
    assert len(got) == 1 and got[0][2] == Decimal("20") and "conflicting" in rejected[0]["reason"]


def test_diff_marks_noise_only_hunks():
    a = [p.as_dict() for p in to_passages("<main><p>Team: $20 per seat per month</p></main><footer>old</footer>", "html")]
    b = [p.as_dict() for p in to_passages("<main><p>Team: $20 per seat per month</p></main><footer>new</footer>", "html")]
    c = [p.as_dict() for p in to_passages("<main><p>Team: $25 per seat per month</p></main><footer>new</footer>", "html")]
    assert [(h["op"], h["region"]) for h in diff_passages(a, b)] == [("replace", "noise")]
    assert [(h["op"], h["region"]) for h in diff_passages(b, c)] == [("replace", "content")]
    assert diff_passages(a, a) == []


def test_parser_bounds_and_malformed_html():
    ps = to_passages("<p>" * 5000 + "<<<>>><p unclosed <b>Team: $20 per seat per month", "html")
    assert len(ps) <= 2000
    assert to_passages("", "text") == []
    assert len(to_passages("x" * 10000, "text")[0].text) == 2000
