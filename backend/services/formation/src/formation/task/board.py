"""Six lane projections retain the same task snapshot used by cards and reports."""

from typing import get_args

from formation.task.models import TaskStatus
from formation.task.read_models import LANES, ParticipantRole
from formation.task.read_snapshot import encode_cursor, filtered, page


def choices(record):
    participants, nodes = {}, {}
    for row in record["rows"]:
        for assignment in row["assignments"]:
            agent, node = assignment["agent"], assignment["node"]
            participants.setdefault(agent["id"], agent)
            if node is not None:
                nodes.setdefault(node["id"], node)

    def ordered(values):
        return sorted(values.values(), key=lambda item: (item["label"] or "", item["id"]))

    return {
        "projects": record["context"]["projects"],
        "participants": ordered(participants),
        "nodes": ordered(nodes),
        "roles": [{"code": code, "label": code.capitalize()} for code in get_args(ParticipantRole)],
        "statuses": [
            {"code": code, "label": code.replace("_", " ").capitalize()}
            for code in get_args(TaskStatus)
        ],
    }


def board(record, filters, limit, selected_task_id=None):
    selected_page = None
    lanes = []
    for code, label, _ in LANES:
        query = filters | {"lane": code}
        result = page(record, query, limit=limit)
        rows = filtered(record, query)
        if selected_task_id is not None and selected_page is None:
            for index, row in enumerate(rows):
                if str(row["id"]) == str(selected_task_id):
                    offset = index - index % limit
                    selected_page = {
                        "lane": code,
                        "cursor": encode_cursor(record["id"], query, offset) if offset else None,
                    }
                    break
        lanes.append(
            {
                "code": code,
                "label": label,
                "total": len(rows),
                "items": result["items"],
                "next_cursor": result["next_cursor"],
            }
        )
    return {
        "selected_page": selected_page,
        "as_of": record["as_of"],
        "snapshot": record["id"],
        "filter_choices": choices(record),
        "lanes": lanes,
    }
