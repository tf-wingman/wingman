"""Commander counts, Done buckets and their board drill-down share one committed snapshot."""

from test_review_lifecycle import active, finish
from test_review_lifecycle import workers as workers
from test_task_catalog import task_catalog as task_catalog
from test_task_replacement import successors as successors


def test_commander_reuses_done_cohort_and_keeps_drilldown_stable(task_catalog, hosting_database):
    data, client = task_catalog, task_catalog.client
    response = client.get("/api/v1/commander")
    assert response.status_code == 200, response.text
    body = response.json()
    metrics = {metric["code"]: metric for metric in body["metrics"]}
    assert {code: metric["value"] for code, metric in metrics.items()} == {
        "project_count": 1,
        "working_task_count": 1,
        "done_7d": 1,
    }
    assert all(metric["state"] == "measured" for metric in body["metrics"])
    assert len(body["daily"]) == 7
    snapshot = metrics["done_7d"]["drill_down"]["query"]["snapshot"]
    report = client.get("/api/v1/reports", params={"snapshot": snapshot}).json()
    assert report["as_of"] == body["as_of"]
    assert [(row["date"], row["metrics"][0]["value"]) for row in body["daily"]] == [
        (row["date"], row["done_count"]) for row in report["daily"]
    ]
    assert (
        finish(client, hosting_database, active(data.database, data.tasks[1]), "done").status_code
        == 201
    )
    for metric in [metrics["done_7d"], *[row["metrics"][0] for row in body["daily"]]]:
        drill = metric["drill_down"]
        board = client.get("/api/v1" + drill["route"], params=drill["query"]).json()
        assert sum(lane["total"] for lane in board["lanes"]) == metric["value"]
    assert client.get("/api/v1/commander", params={"snapshot": snapshot}).json() == body
    latest = {
        row["code"]: row["value"] for row in client.get("/api/v1/commander").json()["metrics"]
    }
    assert latest["done_7d"] == 2 and latest["working_task_count"] == 0


def test_empty_commander_has_measured_zeros_and_seven_days(formation_client):
    response = formation_client.get("/api/v1/commander")
    assert response.status_code == 200, response.text
    body = response.json()
    assert all(metric["value"] == 0 and metric["state"] == "measured" for metric in body["metrics"])
    assert len(body["daily"]) == 7
    assert all(row["metrics"][0]["value"] == 0 for row in body["daily"])
