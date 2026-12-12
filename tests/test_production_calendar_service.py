from datetime import date
from contextlib import contextmanager
import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@127.0.0.1/unused_test")

from app.services.production_calendar_service import (
    calendar_years,
    holiday_rows,
    parse_egov_kurban_ait,
)


def test_year_selection_changes_in_december():
    assert calendar_years(date(2026, 11, 30)) == (2026,)
    assert calendar_years(date(2026, 12, 1)) == (2026, 2027)
    assert calendar_years(date(2027, 1, 1)) == (2027,)


def test_online_date_requires_requested_year_and_first_day():
    html = "<p>В 2026&nbsp;году первый день Курбан-айта приходится на <b>27 мая</b>.</p>"
    assert parse_egov_kurban_ait(html, 2026) == date(2026, 5, 27)
    assert parse_egov_kurban_ait(html, 2027) is None
    assert parse_egov_kurban_ait(html.replace("27 мая", "31 июня"), 2026) is None
    assert parse_egov_kurban_ait(html + html.replace("27 мая", "28 мая"), 2026) is None


def test_yearly_rows_preserve_exclusions_and_use_published_kurban_ait():
    rows = holiday_rows(2027, date(2027, 5, 16))
    assert len(rows) == 17
    assert all(row["date"].startswith("2027-") for row in rows)
    assert [row["date"] for row in rows] == sorted(row["date"] for row in rows)
    assert {row["date"] for row in rows if row["included"] == 0} == {"2027-12-01", "2027-12-17"}
    assert {"date": "2027-05-16", "label": "Курбан Айт", "included": 1} in rows
    assert {"date": "2027-10-25", "label": "День Республики", "included": 1} in rows


def test_unpublished_date_can_be_retried_without_duplicate_or_overwrite(monkeypatch):
    from app.api import admin_production_calendar_routes as routes

    stored = {}

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one_or_none(self):
            return self.value

    class Connection:
        def execute(self, statement, params):
            if "SELECT year" in str(statement):
                return Result(params["year"] if params["year"] in stored else None)
            if params["year"] in stored:
                return Result(None)
            stored[params["year"]] = params["holidays"]
            return Result(params["year"])

    class Engine:
        @contextmanager
        def connect(self):
            yield Connection()

        begin = connect

    monkeypatch.setattr(routes, "engine", Engine())
    monkeypatch.setattr(routes, "current_date", lambda: date(2028, 11, 15))
    monkeypatch.setattr(routes, "find_kurban_ait", lambda year: None)
    assert routes.create_production_calendars() == {
        "results": [{"year": 2028, "status": "date_unavailable"}]
    }
    assert stored == {}

    monkeypatch.setattr(routes, "find_kurban_ait", lambda year: (date(year, 5, 5), "https://example.test/source"))
    assert routes.create_production_calendars() == {"results": [{"year": 2028, "status": "created"}]}
    original = stored[2028]
    assert routes.create_production_calendars() == {"results": [{"year": 2028, "status": "exists"}]}
    assert stored == {2028: original}
