"""Done cohorts use UTC dates; current status counts use the whole captured task set."""

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from statistics import median
from typing import Literal, get_args
from uuid import UUID

from pydantic import model_validator
from wingman_wire.errors import ApiError
from wingman_wire.models import WireModel

from formation.task.models import TaskStatus
from formation.task.read_models import ParticipantFilters, TaskFilters
from formation.task.read_snapshot import filtered


class ReportQuery(ParticipantFilters):
    from_date: date | None = None
    until_date: date | None = None
    snapshot: UUID | None = None

    @model_validator(mode="after")
    def valid_dates(self):
        if self.from_date and self.until_date and self.from_date >= self.until_date:
            raise ValueError("until_date must be after from_date")
        return self


class DrillDown(TaskFilters):
    snapshot: UUID


class DoneBucket(WireModel):
    date: date
    done_count: int
    drill_down: DrillDown


class StatusCount(WireModel):
    status: TaskStatus
    count: int
    drill_down: DrillDown


class Elapsed(WireModel):
    value: float | None
    unit: Literal["seconds"] = "seconds"


class ReportView(WireModel):
    as_of: datetime
    snapshot: UUID
    from_date: date
    until_date: date
    daily: list[DoneBucket]
    cohort_size: int
    median_elapsed: Elapsed
    status_counts: list[StatusCount]


def instant(value):
    return (
        datetime.fromisoformat(value).astimezone(UTC)
        if isinstance(value, str)
        else value.astimezone(UTC)
    )


def midnight(value):
    return datetime.combine(value, time.min, tzinfo=UTC)


def build_report(record, query):
    until = query.until_date or record["as_of"].astimezone(UTC).date() + timedelta(days=1)
    start = query.from_date or until - timedelta(days=7)
    if start >= until:
        raise ApiError(422, "invalid_date_range", "until_date must be after from_date")
    filters = query.model_dump(
        mode="json", include=set(ParticipantFilters.model_fields), exclude_none=True
    )
    rows = filtered(record, filters)
    cohort = [
        row
        for row in rows
        if row["first_done_at"]
        and midnight(start) <= instant(row["first_done_at"]) < midnight(until)
    ]
    counts = Counter(instant(row["first_done_at"]).date() for row in cohort)
    durations = [
        (instant(row["first_done_at"]) - instant(row["created_at"])).total_seconds()
        for row in cohort
    ]
    daily, day = [], start
    while day < until:
        daily.append(
            {
                "date": day,
                "done_count": counts[day],
                "drill_down": filters
                | {
                    "snapshot": record["id"],
                    "done_from": midnight(day),
                    "done_until": midnight(day + timedelta(days=1)),
                },
            }
        )
        day += timedelta(days=1)
    statuses = Counter(row["status"] for row in rows)
    return {
        "as_of": record["as_of"],
        "snapshot": record["id"],
        "from_date": start,
        "until_date": until,
        "daily": daily,
        "cohort_size": len(cohort),
        "median_elapsed": {"value": median(durations) if durations else None, "unit": "seconds"},
        "status_counts": [
            {
                "status": code,
                "count": statuses[code],
                "drill_down": filters | {"snapshot": record["id"], "status": code},
            }
            for code in get_args(TaskStatus)
        ],
    }
