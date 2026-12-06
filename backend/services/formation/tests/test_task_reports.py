"""Reports count distinct Tasks and their drill-downs retain the exact board snapshot."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from formation.task.reports import ReportQuery, build_report
from test_review_lifecycle import active, finish, start
from test_review_lifecycle import workers as workers
from test_task_catalog import task_catalog as task_catalog
from test_task_replacement import successors as successors


def parameters(query):
    return {key: value for key, value in query.items() if value is not None}


def test_report_daily_and_status_drilldowns_keep_totals_after_live_completion(
    task_catalog, hosting_database
):
    data, client = task_catalog, task_catalog.client
    response = client.get("/api/v1/reports")
    assert response.status_code == 200, response.text
    initial = response.json()
    assert len(initial["daily"]) == 7 and initial["cohort_size"] == 1
    assert sum(bucket["done_count"] for bucket in initial["daily"]) == 1
    assert sum(bucket["count"] for bucket in initial["status_counts"]) == 6
    assert initial["median_elapsed"]["unit"] == "seconds"
    with psycopg.connect(data.database) as connection:
        elapsed = connection.execute(
            "SELECT extract(epoch FROM first_done_at-created_at)::float8 "
            "FROM formation.task WHERE first_done_at IS NOT NULL"
        ).fetchone()[0]
    assert initial["median_elapsed"]["value"] == pytest.approx(elapsed)
    done = finish(client, hosting_database, active(data.database, data.tasks[1]), "done")
    assert done.status_code == 201, done.text
    for bucket in initial["daily"]:
        board = client.get("/api/v1/board", params=parameters(bucket["drill_down"])).json()
        assert board["snapshot"] == initial["snapshot"] and board["as_of"] == initial["as_of"]
        assert sum(lane["total"] for lane in board["lanes"]) == bucket["done_count"]
        cards = client.get("/api/v1/tasks", params=parameters(bucket["drill_down"])).json()
        assert len(cards["items"]) == bucket["done_count"]
    for bucket in initial["status_counts"]:
        board = client.get("/api/v1/board", params=parameters(bucket["drill_down"])).json()
        assert sum(lane["total"] for lane in board["lanes"]) == bucket["count"]
    assert client.get("/api/v1/reports", params={"snapshot": initial["snapshot"]}).json() == initial
    assert client.get("/api/v1/reports").json()["cohort_size"] == 2
    old_window = client.get(
        "/api/v1/reports", params={"from_date": "2000-01-01", "until_date": "2000-01-02"}
    ).json()
    assert old_window["cohort_size"] == 0 and old_window["median_elapsed"]["value"] is None
    # Status is observed at snapshot time; it is independent of the Done cohort date window.
    assert sum(bucket["count"] for bucket in old_window["status_counts"]) == 6
    worker = client.get(
        "/api/v1/reports", params={"participant_id": str(data.workers[-1]), "role": "assignee"}
    ).json()
    assert worker["cohort_size"] == 1 and sum(row["count"] for row in worker["status_counts"]) == 1
    assert (
        client.get(
            "/api/v1/reports", params={"from_date": "2026-12-07", "until_date": "2026-12-06"}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/reports?invented=value").status_code == 422
    assert client.get("/api/v1/reports", params={"snapshot": str(uuid4())}).status_code == 410


def test_board_snapshot_can_be_reused_by_reports_without_recapturing_live_changes(task_catalog):
    data, client = task_catalog, task_catalog.client
    board = client.get("/api/v1/board").json()
    start(client, data.agents.settings.node_id, active(data.database, data.tasks[0]))
    report = client.get("/api/v1/reports", params={"snapshot": board["snapshot"]}).json()
    counts = {row["status"]: row["count"] for row in report["status_counts"]}
    assert report["snapshot"] == board["snapshot"] and counts["created"] == 1
    assert counts["in_progress"] == 1
    current = client.get("/api/v1/reports").json()
    assert next(row["count"] for row in current["status_counts"] if row["status"] == "created") == 0


def test_utc_boundaries_and_median_are_computed_from_individual_elapsed_seconds():
    def row(completed, seconds):
        done = datetime.fromisoformat(completed)
        return {
            "first_done_at": completed,
            "last_change_at": completed,
            "created_at": (done - timedelta(seconds=seconds)).isoformat(),
            "status": "done",
        }

    record = {
        "id": uuid4(),
        "as_of": datetime(2026, 12, 6, 12, tzinfo=UTC),
        "rows": [
            row("2026-12-05T23:59:59+00:00", 10),
            row("2026-12-06T00:00:00+00:00", 20),
            row("2026-12-06T07:00:00+07:00", 80),
            row("2026-12-07T00:00:00+00:00", 10000),
        ],
    }
    report = build_report(
        record, ReportQuery(from_date=date(2026, 12, 6), until_date=date(2026, 12, 7))
    )
    assert report["cohort_size"] == 2 and report["median_elapsed"] == {
        "value": 50.0,
        "unit": "seconds",
    }
    assert report["daily"][0]["done_count"] == 2
    assert next(row["count"] for row in report["status_counts"] if row["status"] == "done") == 4
