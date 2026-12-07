//! Wire records retain exact statuses, immutable roles and handoff references.

use serde::Deserialize;
use serde_json::Value;
use std::collections::BTreeMap;
use wingman_terminal::api::Reference;

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Ord, PartialOrd)]
#[serde(rename_all = "snake_case")]
pub enum LaneCode {
    Queue,
    Work,
    Review,
    Rework,
    OnHold,
    Closed,
}

impl LaneCode {
    pub const ALL: [Self; 6] = [
        Self::Queue,
        Self::Work,
        Self::Review,
        Self::Rework,
        Self::OnHold,
        Self::Closed,
    ];
    pub fn code(self) -> &'static str {
        match self {
            Self::Queue => "queue",
            Self::Work => "work",
            Self::Review => "review",
            Self::Rework => "rework",
            Self::OnHold => "on_hold",
            Self::Closed => "closed",
        }
    }
    pub fn label(self) -> &'static str {
        match self {
            Self::Queue => "Queue",
            Self::Work => "Work",
            Self::Review => "Review",
            Self::Rework => "Rework",
            Self::OnHold => "On hold",
            Self::Closed => "Closed",
        }
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Created,
    InProgress,
    Submitted,
    Testing,
    FindingsSubmitted,
    Fixing,
    FixSubmitted,
    Paused,
    Done,
    Failed,
    Blocked,
    StoppedByUser,
    Cancelled,
}

impl Status {
    pub const ALL: [Self; 13] = [
        Self::Created,
        Self::InProgress,
        Self::Submitted,
        Self::Testing,
        Self::FindingsSubmitted,
        Self::Fixing,
        Self::FixSubmitted,
        Self::Paused,
        Self::Done,
        Self::Failed,
        Self::Blocked,
        Self::StoppedByUser,
        Self::Cancelled,
    ];
    pub fn label(self) -> &'static str {
        match self {
            Self::Created => "Created",
            Self::InProgress => "In Progress",
            Self::Submitted => "Submitted",
            Self::Testing => "Testing",
            Self::FindingsSubmitted => "Findings Submitted",
            Self::Fixing => "Fixing",
            Self::FixSubmitted => "Fix Submitted",
            Self::Paused => "Paused",
            Self::Done => "Done",
            Self::Failed => "Failed",
            Self::Blocked => "Blocked",
            Self::StoppedByUser => "Stopped by User",
            Self::Cancelled => "Cancelled",
        }
    }
    pub fn lane(self) -> LaneCode {
        match self {
            Self::Created => LaneCode::Queue,
            Self::InProgress => LaneCode::Work,
            Self::Submitted | Self::Testing => LaneCode::Review,
            Self::FindingsSubmitted | Self::Fixing | Self::FixSubmitted => LaneCode::Rework,
            Self::Paused | Self::StoppedByUser => LaneCode::OnHold,
            Self::Done | Self::Failed | Self::Blocked | Self::Cancelled => LaneCode::Closed,
        }
    }
    pub fn terminal(self) -> bool {
        self.lane() == LaneCode::Closed
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Ord, PartialOrd)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Creator,
    Assignee,
    Tester,
    Fixer,
}
impl Role {
    pub fn label(self) -> &'static str {
        match self {
            Self::Creator => "Creator",
            Self::Assignee => "Assignee",
            Self::Tester => "Tester",
            Self::Fixer => "Fixer",
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct TaskCard {
    pub id: String,
    pub title: String,
    pub project: Reference,
    pub status: Status,
    pub active_role: Option<Role>,
    pub active_agent: Option<Reference>,
    pub prior_phase: Option<Status>,
    pub last_change_at: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Lane {
    pub code: LaneCode,
    pub label: String,
    pub total: u64,
    pub items: Vec<TaskCard>,
    pub next_cursor: Option<String>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct CodeChoice {
    pub code: String,
    pub label: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct FilterChoices {
    pub projects: Vec<Reference>,
    pub participants: Vec<Reference>,
    pub nodes: Vec<Reference>,
    pub roles: Vec<CodeChoice>,
    pub statuses: Vec<CodeChoice>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct SelectedPage {
    pub lane: LaneCode,
    pub cursor: Option<String>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Board {
    pub selected_page: Option<SelectedPage>,
    pub as_of: String,
    pub snapshot: String,
    pub lanes: Vec<Lane>,
    pub filter_choices: FilterChoices,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Resource {
    pub kind: String,
    pub label: String,
    pub reference: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Project {
    pub id: String,
    pub name: String,
    pub workspace: String,
    pub project_manager: Reference,
    pub task_count: u64,
    pub resources: Vec<Resource>,
    pub library_id: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Attachment {
    pub hash: String,
    pub filename: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Payload {
    pub title: String,
    pub description: String,
    pub attachments: Vec<Attachment>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Assignment {
    pub agent: Reference,
    pub node: Option<Reference>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Actor {
    pub kind: String,
    pub id: Option<String>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Pause {
    pub entry_id: String,
    pub role: Role,
    pub reason: String,
    pub at: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Stop {
    pub id: String,
    pub entry_id: String,
    pub state: String,
    pub reason: String,
    pub issuer: Actor,
    pub requested_at: String,
    pub stopped_at: Option<String>,
    pub cutoff_at: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Task {
    pub id: String,
    pub project: Reference,
    pub sequence: u64,
    pub original_payload: Payload,
    pub effective_payload: Payload,
    pub roles: BTreeMap<Role, Option<Assignment>>,
    pub status: Status,
    pub active_role: Option<Role>,
    pub prior_phase: Option<Status>,
    pub pause: Option<Pause>,
    pub stop: Option<Stop>,
    pub related_task_ids: Vec<String>,
    pub successor_id: Option<String>,
    pub dispatch_state: Option<String>,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(untagged)]
pub enum EntryPayload {
    Initial(Payload),
    Appendage {
        comment: String,
        attachments: Vec<Attachment>,
    },
}
#[derive(Clone, Debug, Deserialize)]
pub struct ConversationRef {
    pub conversation_id: String,
    pub entry_id: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct HistoryEntry {
    pub id: String,
    pub sequence: u64,
    pub at: String,
    pub actor: Actor,
    pub role: Option<Role>,
    pub kind: String,
    pub payload: EntryPayload,
    pub from_status: Option<Status>,
    pub to_status: Status,
    pub links: BTreeMap<String, String>,
    pub conversation_ref: Option<ConversationRef>,
    pub amendment: Option<Value>,
}
pub type DrillDown = BTreeMap<String, Option<String>>;
#[derive(Clone, Debug, Deserialize)]
pub struct DoneDay {
    pub date: String,
    pub done_count: u64,
    pub drill_down: DrillDown,
}
#[derive(Clone, Debug, Deserialize)]
pub struct StatusCount {
    pub status: Status,
    pub count: u64,
    pub drill_down: DrillDown,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Elapsed {
    pub value: Option<f64>,
    pub unit: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct Report {
    pub as_of: String,
    pub snapshot: String,
    pub from_date: String,
    pub until_date: String,
    pub daily: Vec<DoneDay>,
    pub cohort_size: u64,
    pub median_elapsed: Elapsed,
    pub status_counts: Vec<StatusCount>,
}

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

pub fn query_path(
    resource: &str,
    filters: &BTreeMap<String, String>,
    snapshot: Option<&str>,
    cursor: Option<&str>,
    limit: usize,
) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    for (key, value) in filters {
        if !["snapshot", "cursor", "limit"].contains(&key.as_str()) && !value.is_empty() {
            query.append_pair(key, value);
        }
    }
    query.append_pair("limit", &limit.clamp(1, 100).to_string());
    if let Some(snapshot) = snapshot {
        query.append_pair("snapshot", snapshot);
    }
    if let Some(cursor) = cursor {
        query.append_pair("cursor", cursor);
    }
    format!("{resource}?{}", query.finish())
}

pub fn drill_filters(drill: &DrillDown) -> BTreeMap<String, String> {
    drill
        .iter()
        .filter_map(|(key, value)| value.as_ref().map(|value| (key.clone(), value.clone())))
        .collect()
}
