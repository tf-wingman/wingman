use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;
use wingman_hangar::model::{Definition, EntryWindow, Instance, NodePage, query_path};
use wingman_terminal::api::{Meta, Page};
use wingman_terminal::profile::Service;

#[derive(Deserialize)]
struct Fixture {
    meta: Meta,
    nodes: NodePage,
    instances: Page<Instance>,
}

#[test]
fn web_directory_records_retain_offline_ended_and_bound_identities() {
    let fixture: Fixture = serde_json::from_str(include_str!("fixtures/directory.json")).unwrap();
    assert_eq!(fixture.meta.service, Service::Hangar);
    assert_eq!(fixture.nodes.membership_etag, "\"membership-1\"");
    let offline = fixture
        .nodes
        .page
        .items
        .iter()
        .find(|node| node.reachability == "offline")
        .unwrap();
    let stale = fixture
        .nodes
        .page
        .items
        .iter()
        .find(|node| node.reachability == "stale")
        .unwrap();
    assert!(offline.observed_at.is_some());
    assert!(stale.observed_at.is_some());
    for agent in &fixture.instances.items {
        assert_eq!(agent.node.id, offline.id);
        assert!(agent.thread_ref.is_some());
        assert!(agent.conversation_id.is_some());
        assert_eq!(agent.bound_revisions["harness"], 3);
    }
    let ended = fixture
        .instances
        .items
        .iter()
        .find(|agent| agent.status == "ended")
        .unwrap();
    assert_eq!(ended.end_reason.as_deref(), Some("thread_lost"));
    assert!(ended.ended_at.is_some());
    let conversations = fixture
        .instances
        .items
        .iter()
        .map(|agent| agent.conversation_id.as_ref().unwrap())
        .collect::<std::collections::BTreeSet<_>>();
    assert_eq!(conversations.len(), fixture.instances.items.len());
}

#[test]
fn transcript_identity_preserves_repeated_text_and_original_control_characters() {
    let text = "Same message.\n  Exact whitespace 🛰️\u{1b}[31m";
    let entries = (1..=2)
        .map(|sequence| {
            json!({
                "id": format!("entry-{sequence}"), "sequence": sequence, "kind": "result",
                "at": "2026-12-06T03:00:00Z", "actor": {"kind": "agent", "id": "agent"},
                "actor_label": "Reviewer", "text": text, "attachments": [],
                "task_ref": {"task_id": "task", "entry_id": format!("task-entry-{sequence}")},
            })
        })
        .collect::<Vec<_>>();
    let window: EntryWindow = serde_json::from_value(json!({
        "items": entries, "previous_cursor": "older", "next_cursor": null,
        "as_of": "2026-12-06T03:00:00Z", "snapshot": "snapshot",
    }))
    .unwrap();
    assert_ne!(window.items[0].id, window.items[1].id);
    assert_ne!(window.items[0].sequence, window.items[1].sequence);
    assert_eq!(window.items[0].text, text);
    assert_eq!(window.items[1].text, text);
    assert_ne!(
        window.items[0].task_ref.as_ref().unwrap().entry_id,
        window.items[1].task_ref.as_ref().unwrap().entry_id
    );
}

#[test]
fn definition_drafts_exclude_service_owned_revision_and_privilege_fields() {
    let definition: Definition = serde_json::from_value(json!({
        "id": "drone", "name": "Custom Drone", "description": "Project work",
        "revision": 7, "origin": "custom", "retired_at": null,
        "compatible_template_ids": ["backend"], "source_id": "built-in", "source_revision": 1,
        "live_usage": 2, "base_group": "drone", "cardinality": "many", "worker_eligible": true,
    }))
    .unwrap();
    let draft = definition.editable(true);
    assert_eq!(
        draft,
        json!({"name": "Custom Drone", "description": "Project work", "compatible_template_ids": ["backend"], "base_group": "drone"})
    );
}

#[test]
fn search_and_cursor_data_survive_query_encoding_without_becoming_other_parameters() {
    let filters = BTreeMap::from([
        ("q".into(), "cash & liabilities + 日本語 #1".into()),
        ("kind".into(), "question".into()),
    ]);
    let path = query_path("conversations", &filters, Some("cursor=two&limit=10000"));
    let url = url::Url::parse(&format!("https://hangar.example/fleet/api/v1/{path}")).unwrap();
    let query = url.query_pairs().into_owned().collect::<BTreeMap<_, _>>();
    assert_eq!(query["limit"], "50");
    assert_eq!(query["q"], filters["q"]);
    assert_eq!(query["cursor"], "cursor=two&limit=10000");
}
