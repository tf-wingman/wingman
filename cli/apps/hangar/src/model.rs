//! Hangar wire records retain immutable identities and literal transcript content.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use wingman_terminal::api::{Page, Reference};

#[derive(Clone, Debug, Deserialize)]
pub struct Ssh {
    pub user: String,
    pub host: String,
    pub port: u16,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Node {
    pub id: String,
    pub ssh: Ssh,
    pub role: String,
    pub https_base: String,
    pub reachability: String,
    pub observed_at: Option<String>,
    pub instance_count: u64,
    pub membership_revision: u64,
    pub revision: u64,
    pub retired_at: Option<String>,
    pub coordinator: Option<Reference>,
    pub blockers: Vec<Value>,
}

impl Node {
    pub fn name(&self) -> String {
        format!("{}@{}", self.ssh.user, self.ssh.host)
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct NodePage {
    #[serde(flatten)]
    pub page: Page<Node>,
    pub membership_revision: u64,
    pub membership_etag: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Instance {
    pub id: String,
    pub label: String,
    pub node: Reference,
    pub group: Reference,
    pub template: Reference,
    pub harness: Reference,
    pub base_group: String,
    pub bound_revisions: BTreeMap<String, u64>,
    pub workspace: String,
    pub project_id: Option<String>,
    pub connector: String,
    pub thread_ref: Option<String>,
    pub model: String,
    pub effort: String,
    pub status: String,
    pub revision: u64,
    pub observed_at: Option<String>,
    pub reachability: String,
    pub conversation_id: Option<String>,
    pub ended_at: Option<String>,
    pub end_reason: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Definition {
    pub id: String,
    pub name: String,
    pub description: String,
    pub revision: u64,
    pub origin: String,
    pub retired_at: Option<String>,
    pub compatible_template_ids: Vec<String>,
    pub source_id: Option<String>,
    pub source_revision: Option<u64>,
    pub live_usage: u64,
    #[serde(flatten)]
    pub fields: BTreeMap<String, Value>,
}

impl Definition {
    pub fn editable(&self, groups: bool) -> Value {
        let mut fields = serde_json::Map::from_iter([
            ("name".into(), Value::from(self.name.clone())),
            ("description".into(), Value::from(self.description.clone())),
            (
                "compatible_template_ids".into(),
                serde_json::json!(self.compatible_template_ids),
            ),
        ]);
        let keys: &[&str] = if groups {
            &["base_group"]
        } else {
            &[
                "connector",
                "instructions",
                "default_model",
                "default_effort",
            ]
        };
        for key in keys {
            if let Some(value) = self.fields.get(*key) {
                fields.insert((*key).into(), value.clone());
            }
        }
        Value::Object(fields)
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Template {
    pub id: String,
    pub name: String,
    pub compatible_groups: Vec<Reference>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Anchor {
    pub entry_id: String,
    pub sequence: u64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Conversation {
    pub id: String,
    pub agent: Reference,
    pub node: Reference,
    pub latest_at: Option<String>,
    pub latest_sequence: u64,
    pub matching_anchors: Vec<Anchor>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Actor {
    pub kind: String,
    pub id: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Attachment {
    pub hash: String,
    pub filename: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct TaskReference {
    pub task_id: String,
    pub entry_id: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Entry {
    pub id: String,
    pub sequence: u64,
    pub kind: String,
    pub at: String,
    pub actor: Actor,
    pub actor_label: Option<String>,
    pub text: String,
    pub attachments: Vec<Attachment>,
    pub source_message_id: Option<String>,
    pub dispatch_id: Option<String>,
    pub task_ref: Option<TaskReference>,
    pub dm: Option<Value>,
    pub delivery_state: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct EntryWindow {
    pub items: Vec<Entry>,
    pub previous_cursor: Option<String>,
    pub next_cursor: Option<String>,
    pub as_of: String,
    pub snapshot: String,
}

#[derive(Clone, Debug)]
pub enum Record {
    Node(Node),
    Instance(Box<Instance>),
    Definition(Definition),
    Conversation(Conversation),
}

impl Record {
    pub fn id(&self) -> &str {
        match self {
            Self::Node(value) => &value.id,
            Self::Instance(value) => &value.id,
            Self::Definition(value) => &value.id,
            Self::Conversation(value) => &value.id,
        }
    }

    pub fn title(&self) -> String {
        match self {
            Self::Node(value) => value.name(),
            Self::Instance(value) => value.label.clone(),
            Self::Definition(value) => value.name.clone(),
            Self::Conversation(value) => reference(&value.agent).into(),
        }
    }
}

pub fn reference(value: &Reference) -> &str {
    value.label.as_deref().unwrap_or(&value.id)
}

pub fn query_path(
    collection: &str,
    filters: &BTreeMap<String, String>,
    cursor: Option<&str>,
) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    query.append_pair("limit", "50");
    for (key, value) in filters {
        if !value.is_empty() {
            query.append_pair(key, value);
        }
    }
    if let Some(cursor) = cursor {
        query.append_pair("cursor", cursor);
    }
    format!("{collection}?{}", query.finish())
}
