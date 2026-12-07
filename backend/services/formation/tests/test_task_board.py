"""Board totals, lane pages and historical selectors share one stable task catalog."""

import psycopg
from test_review_lifecycle import active, start
from test_review_lifecycle import workers as workers
from test_task_catalog import task_catalog as task_catalog
from test_task_replacement import successors as successors


def test_all_six_lanes_and_historical_choices_match_task_pages(task_catalog):
    data, client = task_catalog, task_catalog.client
    response = client.get("/api/v1/board")
    assert response.status_code == 200, response.text
    initial = response.json()
    assert [lane["code"] for lane in initial["lanes"]] == [
        "queue",
        "work",
        "review",
        "rework",
        "on_hold",
        "closed",
    ]
    assert [lane["total"] for lane in initial["lanes"]] == [1] * 6
    assert sum(lane["total"] for lane in initial["lanes"]) == 6
    assert len(initial["filter_choices"]["participants"]) == 7
    assert len(initial["filter_choices"]["statuses"]) == 13
    assert [row["code"] for row in initial["filter_choices"]["roles"]] == [
        "creator",
        "assignee",
        "tester",
        "fixer",
    ]
    for lane in initial["lanes"]:
        page = client.get(
            "/api/v1/tasks", params={"snapshot": initial["snapshot"], "lane": lane["code"]}
        ).json()
        assert page["items"] == lane["items"] and page["snapshot"] == initial["snapshot"]
        assert page["as_of"] == initial["as_of"]
    closed_worker = data.workers[-1]
    with psycopg.connect(data.database) as connection:
        connection.execute(
            "UPDATE hangar.agent_instance SET label='Later label',status_id=6,"
            "ended_at=clock_timestamp(),end_reason='thread_lost' WHERE id=%s",
            (closed_worker,),
        )
    old = client.get("/api/v1/board", params={"snapshot": initial["snapshot"]})
    assert old.json() == initial
    assert (
        client.get(
            "/api/v1/board",
            params={"snapshot": initial["snapshot"]},
            headers={"If-None-Match": old.headers["etag"]},
        ).status_code
        == 304
    )
    historical = client.get(
        "/api/v1/board", params={"participant_id": str(closed_worker), "role": "assignee"}
    ).json()
    assert [lane["total"] for lane in historical["lanes"]] == [0, 0, 0, 0, 0, 1]
    participant = next(
        row
        for row in historical["filter_choices"]["participants"]
        if row["id"] == str(closed_worker)
    )
    assert participant["label"] == "Successor 2"


def test_lane_cursor_uses_board_snapshot_after_a_live_card_moves(task_catalog):
    data, client = task_catalog, task_catalog.client
    original = client.get("/api/v1/board").json()
    start(client, data.agents.settings.node_id, active(data.database, data.tasks[0]))
    current = client.get("/api/v1/board?limit=1").json()
    work = next(lane for lane in current["lanes"] if lane["code"] == "work")
    assert work["total"] == 2 and len(work["items"]) == 1 and work["next_cursor"]
    page = client.get("/api/v1/tasks", params={"lane": "work", "cursor": work["next_cursor"]})
    assert page.status_code == 200, page.text
    assert page.json()["snapshot"] == current["snapshot"]
    assert len({item["id"] for item in work["items"] + page.json()["items"]}) == 2
    selected = page.json()["items"][0]["id"]
    query = {"snapshot": current["snapshot"], "limit": 1, "selected_task_id": selected}
    location = client.get("/api/v1/board", params=query).json()["selected_page"]
    assert location == {"lane": "work", "cursor": work["next_cursor"]}
    assert (
        client.get("/api/v1/board", params=query | {"status": "done"}).json()["selected_page"]
        is None
    )
    assert client.get("/api/v1/board", params={"snapshot": original["snapshot"]}).json() == original
    creator = client.get(
        "/api/v1/board", params={"participant_id": str(data.agents.manager), "role": "creator"}
    ).json()
    assert sum(lane["total"] for lane in creator["lanes"]) == 6
    assert client.get("/api/v1/board?invented=value").status_code == 422
