import pytest

from launchpad.domain.evidence import QuoteMatch
from launchpad.domain.quotes import days_stated, durations_in, locate, numbers_in

PAGE = """# Verification

Apps that request **sensitive scopes** must complete [verification](https://x.test/v)
before more than 100 users can connect. The review “typically” takes 3–5 business days
once every document has been received by the team.
"""


def test_exact_quote():
    assert locate("must complete", PAGE).match is QuoteMatch.EXACT


def test_markup_links_and_smart_quotes_are_ignored():
    result = locate(
        "Apps that request sensitive scopes must complete verification before more than 100 users",
        PAGE,
    )
    assert result.match is QuoteMatch.NORMALIZED
    assert "**sensitive scopes**" in result.text
    assert locate('The review "typically" takes 3-5 business days', PAGE).match is (
        QuoteMatch.NORMALIZED
    )


def test_small_slip_is_repaired_to_the_documents_own_words():
    result = locate(
        "The review typically takes 3-5 business days once each document has been received", PAGE
    )
    assert result.match is QuoteMatch.REPAIRED
    assert "once every document" in result.text


def test_a_changed_number_is_never_repaired():
    quote = "The review typically takes 3-9 business days once every document has been received"
    assert locate(quote, PAGE).match is QuoteMatch.NOT_FOUND


@pytest.mark.parametrize(
    "quote",
    ["Verification is optional for every application on the platform.", "", "short"],
)
def test_absent_quotes_are_not_found(quote):
    assert locate(quote, PAGE).match is QuoteMatch.NOT_FOUND


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("takes 2-4 weeks", {("2", "week"), ("4", "week")}),
        ("within 15 to 20 days", {("15", "day"), ("20", "day")}),
        ("about two business days", {("2", "day")}),
        ("a 60-minute token", {("60", "minute")}),
        ("ten (10) days written notice", {("10", "day")}),
        ("up to 100 users", set()),
        ("in days of old", set()),
    ],
)
def test_durations(text, expected):
    assert durations_in(text) == expected


def test_business_days_count_as_the_calendar_days_they_span():
    assert days_stated("up to 10 business days") == {10.0, 14.0}
    assert days_stated("in 2 weeks") == {14.0}


def test_numbers_read_words_and_separators():
    assert numbers_in("1,000 users across three apps") == {"1000", "3"}
