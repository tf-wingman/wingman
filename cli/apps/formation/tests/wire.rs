use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use wingman_formation::model::*;
use wingman_terminal::api::{Meta, Page};
use wingman_terminal::profile::Service;

#[derive(Deserialize)]
struct Fixture {
    meta: Meta,
    board: Board,
    projects: Page<Project>,
    task: Task,
    history: Page<HistoryEntry>,
    stopped: Task,
    cancelled: Task,
    reports: Report,
}
fn fixture() -> Fixture {
    serde_json::from_str(include_str!("fixtures/web.json")).unwrap()
}

#[test]
fn browser_responses_preserve_thirteen_statuses_in_exactly_six_lanes() {
    let f = fixture();
    assert_eq!(f.meta.service, Service::Formation);
    assert_eq!(f.board.lanes.len(), 6);
    assert_eq!(f.board.lanes.iter().map(|lane| lane.total).sum::<u64>(), 69);
    let mut seen = BTreeSet::new();
    for lane in &f.board.lanes {
        assert!(lane.items.len() <= 25);
        for card in &lane.items {
            assert_eq!(card.status.lane(), lane.code);
            assert!(seen.insert(card.id.clone()));
        }
    }
    for status in Status::ALL {
        assert!(
            f.board
                .lanes
                .iter()
                .flat_map(|lane| &lane.items)
                .any(|card| card.status == status)
        );
    }
    assert_eq!(
        Status::ALL
            .into_iter()
            .filter(|status| status.terminal())
            .count(),
        4
    );
    assert_eq!(f.projects.items.len(), 2);
    assert_eq!(f.board.filter_choices.statuses.len(), 13);
}
#[test]
fn one_agent_in_two_roles_keeps_role_attribution_and_round_references() {
    let f = fixture();
    assert_eq!(f.task.status, Status::Done);
    assert_eq!(
        f.task.roles[&Role::Tester].as_ref().unwrap().agent.id,
        f.task.roles[&Role::Fixer].as_ref().unwrap().agent.id
    );
    assert_eq!(f.history.items.len(), 16);
    for (index, entry) in f.history.items.iter().enumerate() {
        assert_eq!(entry.sequence, index as u64 + 1);
    }
    let fixer = &f.history.items[7];
    let tester = &f.history.items[9];
    assert_eq!(fixer.actor.id, tester.actor.id);
    assert_eq!(fixer.role, Some(Role::Fixer));
    assert_eq!(tester.role, Some(Role::Tester));
    assert!(fixer.links.contains_key("findings_entry_id"));
    assert!(tester.links.contains_key("evaluated_submission_id"));
    assert!(
        f.history
            .items
            .last()
            .unwrap()
            .links
            .contains_key("supersedes_entry_id")
    );
    assert_ne!(
        f.task.original_payload.description,
        f.task.effective_payload.description
    );
}
#[test]
fn stops_successors_and_report_cohorts_survive_the_wire_unchanged() {
    let f = fixture();
    assert_eq!(f.stopped.status, Status::StoppedByUser);
    let stop = f.stopped.stop.unwrap();
    assert!(stop.stopped_at.is_some());
    assert_ne!(stop.requested_at, stop.stopped_at.unwrap());
    assert_eq!(f.stopped.prior_phase, Some(Status::Fixing));
    assert_eq!(f.cancelled.status, Status::Cancelled);
    assert!(f.cancelled.successor_id.is_some());
    assert_eq!(f.reports.cohort_size, 2);
    assert_eq!(f.reports.median_elapsed.value, Some(7200.0));
    assert_eq!(f.reports.median_elapsed.unit, "seconds");
    assert_eq!(
        f.reports
            .daily
            .iter()
            .map(|day| day.done_count)
            .sum::<u64>(),
        2
    );
    assert_eq!(
        f.reports
            .status_counts
            .iter()
            .map(|row| row.count)
            .sum::<u64>(),
        69
    );
}
#[test]
fn cursors_and_filters_are_encoded_without_overriding_the_page_bound() {
    let filters = BTreeMap::from([
        ("participant_id".into(), "worker & 日本語".into()),
        ("limit".into(), "100000".into()),
    ]);
    let path = query_path(
        "tasks",
        &filters,
        Some("one snapshot"),
        Some("cursor&limit=10000"),
        500,
    );
    let url = url::Url::parse(&format!("https://formation.example/control/api/v1/{path}")).unwrap();
    let values = url.query_pairs().into_owned().collect::<BTreeMap<_, _>>();
    assert_eq!(values["limit"], "100");
    assert_eq!(values["participant_id"], "worker & 日本語");
    assert_eq!(values["cursor"], "cursor&limit=10000");
    let nulls = BTreeMap::from([
        ("project_id".into(), None),
        ("snapshot".into(), Some("one snapshot".into())),
    ]);
    assert!(!drill_filters(&nulls).contains_key("project_id"));
}
