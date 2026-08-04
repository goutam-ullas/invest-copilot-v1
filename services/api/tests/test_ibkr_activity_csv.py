import csv
import io
from datetime import date

from app.integrations.ibkr.activity_csv import validate_activity_archive_csv


def _archive_csv(*, account="U1234567", include_trade=True):
    sections = {
        "Account Information": (["Field Name", "Field Value"], [["Account", account]]),
        "Cash Report": (["Currency", "Account"], [["EUR", account]]),
        "Corporate Actions": (["Account"], [[account]]),
        "Deposits & Withdrawals": (["Account"], [[account]]),
        "Dividends": (["Account"], [[account]]),
        "Fees": (["Account"], [[account]]),
        "Financial Instrument Information": (["Conid"], [["1"]]),
        "Net Asset Value": (["Total"], [["1"]]),
        "Open Positions": (["Symbol"], [["ABC"]]),
        "Realized & Unrealized Performance Summary": (["Symbol"], [["ABC"]]),
        "Statement": (["Field Name", "Field Value"], [["Period", "January 1, 2021 - December 31, 2021"]]),
        "Trades": (["Account"], [[account]] if include_trade else []),
        "Transfers": (["Account"], [[account]]),
        "Withholding Tax": (["Account"], [[account]]),
    }
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    for section, (headers, rows) in sections.items():
        writer.writerow([section, "Header", *headers])
        writer.writerows([section, "Data", *row] for row in rows)
    return buffer.getvalue().encode()


def test_activity_archive_validates_period_scope_and_sections():
    result = validate_activity_archive_csv(
        _archive_csv(),
        expected_account_ids={"U1234567"},
        required_start=date(2021, 1, 8),
        required_end=date(2021, 12, 31),
    )

    assert result.valid is True
    assert result.blockers == ()
    assert result.redacted_summary()["account_scope_count"] == 1
    assert "U1234567" not in str(result.redacted_summary())


def test_activity_archive_rejects_wrong_scope_and_empty_required_section():
    result = validate_activity_archive_csv(
        _archive_csv(account="U7654321", include_trade=False),
        expected_account_ids={"U1234567"},
        required_start=date(2021, 1, 8),
        required_end=date(2021, 12, 31),
    )

    assert "archive_statement_account_scope_mismatch" in result.blockers
    assert "archive_section_empty:Trades" not in result.blockers


def test_activity_archive_accepts_owner_confirmed_historical_identifier():
    data = _archive_csv().replace(
        b"U1234567", b'"U1234567, U7654321"', 1
    )
    result = validate_activity_archive_csv(
        data,
        expected_account_ids={"U1234567"},
        historical_account_aliases={"U7654321"},
        required_start=date(2021, 1, 8),
        required_end=date(2021, 12, 31),
    )

    assert result.valid is True
    assert len(result.account_ids) == 2
