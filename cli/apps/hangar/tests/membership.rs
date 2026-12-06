use reqwest::Method;
use serde_json::{Value, json};
use wingman_hangar::{
    membership::{Membership, Probe, Reply, Snapshot, Target},
    model::{Instance, NodePage},
};
use wingman_terminal::{
    api::{Page, ServiceClient},
    profile::Service,
};

fn fixture() -> Value {
    serde_json::from_str(include_str!("fixtures/directory.json")).unwrap()
}

fn snapshot() -> Snapshot {
    let fixture = fixture();
    Snapshot {
        membership: serde_json::from_value::<NodePage>(fixture["nodes"].clone()).unwrap(),
        node: None,
        instances: Some(
            serde_json::from_value::<Page<Instance>>(fixture["instances"].clone()).unwrap(),
        ),
    }
}

fn client() -> ServiceClient {
    ServiceClient::new(
        "https://hangar.example/prefix/api/v1",
        Service::Hangar,
        None,
    )
    .unwrap()
}

#[test]
fn fingerprint_approval_and_successful_preflight_are_required_before_add() {
    let mut dialog = Membership::new(
        1,
        Some(Target {
            user: "owner".into(),
            host: "secondary".into(),
            port: 2222,
            identity_ref: "fleet".into(),
            https_base: "https://secondary.example/api/v1".into(),
        }),
        None,
    );
    dialog.snapshot = Some(snapshot());
    assert!(dialog.commit_request(client()).is_err());
    assert!(dialog.probe_request(client(), true).is_err());
    dialog.probe = Some(Probe::ConfirmationRequired {
        fingerprint: "SHA256:exact-key".into(),
    });
    let approval = dialog.probe_request(client(), true).unwrap();
    assert_eq!(approval.path, "node-probes");
    assert_eq!(approval.body["approved_fingerprint"], "SHA256:exact-key");
    assert_eq!(approval.body["port"], 2222);
    assert!(dialog.commit_request(client()).is_err());
    dialog.probe = Some(
        serde_json::from_value(json!({
            "state": "verified", "fingerprint": "SHA256:exact-key", "probe_id": "probe",
            "expires_at": "2026-12-06T05:00:00Z", "node_identity": {
                "id": "secondary", "user": "owner", "host": "secondary", "role": "secondary"
            }, "cluster_id": "fleet", "api_major": 1, "installed": true, "https_reachable": true
        }))
        .unwrap(),
    );
    let addition = dialog.commit_request(client()).unwrap();
    assert_eq!(addition.method, Method::POST);
    assert_eq!(addition.path, "nodes");
    assert_eq!(addition.etag.as_deref(), Some("\"membership-1\""));
    assert_eq!(
        addition.body,
        json!({"actor": {"kind": "commander"}, "probe_id": "probe"})
    );
}

#[test]
fn removal_requires_fresh_readiness_and_captures_the_exact_secondary() {
    let nodes = snapshot().membership.page.items;
    let mut dialog = Membership::new(3, None, Some(nodes[0].clone()));
    dialog.snapshot = Some(snapshot());
    assert!(dialog.commit_request(client()).is_err()); // Main stays protected.
    dialog.node = Some(nodes[2].clone());
    dialog.snapshot = None;
    assert!(dialog.commit_request(client()).is_err());
    dialog.snapshot = Some(snapshot());
    dialog.node.as_mut().unwrap().blockers = vec![json!({"kind": "live_instance", "id": "worker"})];
    assert!(dialog.commit_request(client()).is_err());
    dialog.node.as_mut().unwrap().blockers.clear();
    dialog.loading = true;
    assert!(dialog.commit_request(client()).is_err());
    dialog.loading = false;
    let removal = dialog.commit_request(client()).unwrap();
    assert_eq!(removal.method, Method::DELETE);
    assert_eq!(removal.path, format!("nodes/{}", nodes[2].id));
    assert_eq!(removal.etag.as_deref(), Some("\"membership-1\""));
}

#[test]
fn a_closed_dialogs_queued_read_cannot_replace_a_new_dialog() {
    let mut current = Membership::new(9, Some(Target::default()), None);
    assert!(!current.accept(Reply {
        serial: 8,
        generation: 0,
        result: Ok(snapshot())
    }));
    assert!(!current.accept(Reply {
        serial: 9,
        generation: 1,
        result: Ok(snapshot())
    }));
    assert!(current.snapshot.is_none());
    assert!(current.accept(Reply {
        serial: 9,
        generation: 0,
        result: Ok(snapshot())
    }));
    assert!(current.snapshot.is_some());
}
