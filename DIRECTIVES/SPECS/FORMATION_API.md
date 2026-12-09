# Formation API payloads

## Project requests

`POST /projects/{project_id}/requests` accepts
`{"actor":{"kind":"commander"},"payload":{"comment":"Review the delivery plan","attachments":[]}}`.
An administrator agent supplies its own actor ID and can include
`source_conversation_ref` as the originating Conversation UUID. Use
`Idempotency-Key` to recover the queued `202` receipt.

`GET /projects/{project_id}/requests/{request_id}` returns the current
receipt. The parent `/requests` collection is paged. Each receipt contains
`request_id`, `project_id`, `manager_id`, `dispatch_id`, `state`,
`task_ids`, and nullable `conversation_id`, `input_entry_id`,
`output_entry_id` and `error_code`. A committed request begins in `queued`.
The manager's turn then supplies its execution state. A manager that ends
before admission makes the request `unavailable`.

The assigned Project Manager supplies `project_request_id` when creating
Tasks for the request. Formation returns those Tasks' exact IDs in the
request receipt.

## Questions awaiting Task input

`GET /tasks/{task_id}/questions` pages the question entries that have no
linked answer. Submit the reply through `POST /tasks/{task_id}/entries` with
kind `answer` and `links.question_entry_id` set to the selected entry.
Task resumption is a separate command addressed to its current interruption.

On `GET /board`, optional `selected_task_id` identifies a card to locate within the filtered snapshot. The response’s `selected_page` is null when the selection is absent or excluded. Otherwise it contains the lane and its page cursor (null on the first page). Use that cursor with the same snapshot, lane, filters and limit on `GET /tasks`.
