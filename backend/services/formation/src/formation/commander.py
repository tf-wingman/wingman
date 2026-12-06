"""Commander summaries reuse the board's captured Task set and Done cohorts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from wingman_wire.http import representation
from wingman_wire.models import CommanderView, Metric, WireModel

from formation.task.read_snapshot import capture
from formation.task.reports import ReportQuery, build_report, midnight


class CommanderQuery(WireModel):
    snapshot: UUID | None = None


def summary(record, settings):
    report = build_report(record, ReportQuery())
    observed = record["as_of"]
    snapshot = str(record["id"])

    def metric(code, value, *, route=None, query=None, start=None, end=None):
        return Metric(
            code=code,
            value=value,
            unit="projects" if code == "project_count" else "tasks",
            state="measured",
            observed_at=observed,
            window_start=start,
            window_end=end,
            reporting_count=None,
            eligible_count=None,
            drill_down={"route": route, "query": query or {}} if route else None,
        )

    daily = [
        {
            "date": bucket["date"],
            "metrics": [
                metric(
                    "done_count",
                    bucket["done_count"],
                    route="/board",
                    query=bucket["drill_down"],
                    start=midnight(bucket["date"]),
                    end=bucket["drill_down"]["done_until"],
                )
            ],
        }
        for bucket in report["daily"]
    ]
    start, end = midnight(report["from_date"]), midnight(report["until_date"])
    return CommanderView(
        commander={"label": "Commander"},
        deployment={"id": settings.deployment_id, "label": settings.deployment_label},
        as_of=observed,
        metrics=[
            metric("project_count", len(record["context"]["projects"]), route="/projects"),
            metric(
                "working_task_count",
                sum(
                    row["status"] in ("in_progress", "testing", "fixing") for row in record["rows"]
                ),
                route="/reports",
                query={"snapshot": snapshot},
            ),
            metric(
                "done_7d",
                report["cohort_size"],
                route="/board",
                query={
                    "snapshot": snapshot,
                    "done_from": start.isoformat(),
                    "done_until": end.isoformat(),
                },
                start=start,
                end=end,
            ),
        ],
        daily=daily,
    )


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("commander")

    @router.get("/commander", response_model=CommanderView)
    async def commander(request: Request, query: Annotated[CommanderQuery, Query()]):
        async with app.state.database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            record = await capture(app.state.database, connection, query.snapshot)
        return representation(request, summary(record, app.state.settings))

    app.include_router(router)
