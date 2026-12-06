"""Cluster telemetry distinguishes measured zero from missing provider token counts."""

from datetime import UTC, datetime, time, timedelta

from fastapi import APIRouter, Request
from wingman_wire.http import representation
from wingman_wire.models import CommanderView, Metric

from hangar.agent_registry.nodes import NodeDirectory


def midnight(day):
    return datetime.combine(day, time.min, UTC)


def token_metric(code, observed, start, end, eligible, reporting, value, *, known=None):
    known = reporting if known is None else known
    if not eligible or reporting == eligible:
        state = "measured"
    else:
        state = "partial" if known else "missing"
    return Metric(
        code=code,
        value=value if known or not eligible else None,
        unit="tokens",
        state=state,
        observed_at=observed,
        window_start=start,
        window_end=end,
        reporting_count=reporting,
        eligible_count=eligible,
        drill_down=None,
    )


async def summary(database, settings, *, now=None):
    observed = now or datetime.now(UTC)
    start = midnight(observed.astimezone(UTC).date() - timedelta(days=6))
    end = start + timedelta(days=7)
    async with database.transaction() as connection:
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        agents = await (
            await connection.execute(
                "SELECT count(*) AS n FROM hangar.agent_instance "
                "WHERE cluster_id=%s AND ended_at IS NULL",
                (settings.cluster_id,),
            )
        ).fetchone()
        nodes = await NodeDirectory(database, settings).read(connection, now=observed)
        daily = await (
            await connection.execute(
                "WITH counts AS (SELECT t.completed_at,"
                "CASE WHEN jsonb_typeof(t.usage->'inputTokens')='number' THEN "
                "(t.usage->>'inputTokens')::numeric END AS i,"
                "CASE WHEN jsonb_typeof(t.usage->'outputTokens')='number' THEN "
                "(t.usage->>'outputTokens')::numeric END AS o "
                "FROM hangar.thread_turn t JOIN hangar.agent_instance a ON a.id=t.instance_id "
                "WHERE a.cluster_id=%s AND t.state_id=3 "
                "AND t.completed_at>=%s AND t.completed_at<%s),"
                "valid AS (SELECT completed_at,"
                "CASE WHEN i>=0 AND trunc(i)=i THEN i END AS i,"
                "CASE WHEN o>=0 AND trunc(o)=o THEN o END AS o FROM counts) "
                "SELECT (completed_at AT TIME ZONE 'UTC')::date AS day,count(*) AS eligible,"
                "count(i) AS input_reporting,count(o) AS output_reporting,"
                "count(*) FILTER (WHERE i IS NOT NULL AND o IS NOT NULL) AS total_reporting,"
                "count(*) FILTER (WHERE i IS NOT NULL OR o IS NOT NULL) AS known,"
                "COALESCE(sum(i),0) AS input_tokens,COALESCE(sum(o),0) AS output_tokens "
                "FROM valid GROUP BY 1 ORDER BY 1",
                (settings.cluster_id, start, end),
            )
        ).fetchall()
    by_day = {row["day"]: row for row in daily}
    totals = {
        key: sum(int(row[key]) for row in daily)
        for key in (
            "eligible",
            "input_reporting",
            "output_reporting",
            "total_reporting",
            "known",
            "input_tokens",
            "output_tokens",
        )
    }

    def tokens(row, begin, until, suffix=""):
        return [
            token_metric(
                "input_tokens" + suffix,
                observed,
                begin,
                until,
                row["eligible"],
                row["input_reporting"],
                int(row["input_tokens"]),
            ),
            token_metric(
                "output_tokens" + suffix,
                observed,
                begin,
                until,
                row["eligible"],
                row["output_reporting"],
                int(row["output_tokens"]),
            ),
            token_metric(
                "total_tokens" + suffix,
                observed,
                begin,
                until,
                row["eligible"],
                row["total_reporting"],
                int(row["input_tokens"] + row["output_tokens"]),
                known=row["known"],
            ),
        ]

    metrics = [
        Metric(
            code="agent_count",
            value=agents["n"],
            unit="agents",
            state="measured",
            observed_at=observed,
            window_start=None,
            window_end=None,
            reporting_count=None,
            eligible_count=None,
            drill_down={"route": "/instances", "query": {}},
        ),
        Metric(
            code="reachable_node_count",
            value=sum(n["reachability"] == "reachable" for n in nodes),
            unit="nodes",
            state="measured",
            observed_at=observed,
            window_start=None,
            window_end=None,
            reporting_count=None,
            eligible_count=None,
            drill_down={"route": "/nodes", "query": {}},
        ),
        *tokens(totals, start, end, "_7d"),
    ]
    return CommanderView(
        commander={"label": "Commander"},
        deployment={"id": settings.deployment_id, "label": settings.deployment_label},
        as_of=observed,
        metrics=metrics,
        daily=[
            {
                "date": (start + timedelta(days=offset)).date(),
                "metrics": tokens(
                    by_day.get((start + timedelta(days=offset)).date(), dict.fromkeys(totals, 0)),
                    start + timedelta(days=offset),
                    start + timedelta(days=offset + 1),
                ),
            }
            for offset in range(7)
        ],
    )


def configure(app):
    router = APIRouter(prefix=app.state.settings.api_prefix)
    app.state.capabilities.append("commander")

    @router.get("/commander", response_model=CommanderView)
    async def commander(request: Request):
        return representation(request, await summary(app.state.database, app.state.settings))

    app.include_router(router)
