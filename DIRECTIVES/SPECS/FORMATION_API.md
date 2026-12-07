# Formation API payloads

On `GET /board`, optional `selected_task_id` identifies a card to locate within the filtered snapshot. The response’s `selected_page` is null when the selection is absent or excluded. Otherwise it contains the lane and its page cursor (null on the first page). Use that cursor with the same snapshot, lane, filters and limit on `GET /tasks`.
