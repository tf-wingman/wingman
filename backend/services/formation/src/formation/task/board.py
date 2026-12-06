"""Six lane projections retain the same task snapshot used by cards and reports."""

from typing import get_args

from formation.task.models import TaskStatus
from formation.task.read_models import LANES, ParticipantRole
from formation.task.read_snapshot import filtered, page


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


def board(record, filters, limit):
    lanes = []
    for code, label, _ in LANES:
        query = filters | {"lane": code}
        result = page(record, query, limit=limit)
        lanes.append(
            {
                "code": code,
                "label": label,
                "total": len(filtered(record, query)),
                "items": result["items"],
                "next_cursor": result["next_cursor"],
            }
        )
    return {
        "as_of": record["as_of"],
        "snapshot": record["id"],
        "filter_choices": choices(record),
        "lanes": lanes,
    }
