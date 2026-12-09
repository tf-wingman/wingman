//! Hangar records displayed in the fleet and Conversation views.

use serde::Deserialize;
use std::fmt::Write as _;
use wingman_client::{
    api::{Meta, Reference, web_link},
    coding::Attachment,
};

#[derive(Clone, Deserialize)]
pub struct Instance {
    pub id: String,
    pub label: String,
    pub node: Reference,
    pub group: Reference,
    #[serde(default)]
    pub base_group: String,
    pub workspace: String,
    pub connector: String,
    pub model: String,
    pub status: String,
    pub reachability: String,
    pub project_id: Option<String>,
    pub conversation_id: Option<String>,
}

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

#[derive(Deserialize)]
pub struct Conversation {
    items: Vec<Entry>,
    pub previous_cursor: Option<String>,
    pub next_cursor: Option<String>,
}

#[derive(Deserialize)]
struct Entry {
    id: Option<String>,
    sequence: u64,
    kind: String,
    at: String,
    actor: Actor,
    actor_label: Option<String>,
    text: String,
    commander_text: Option<String>,
    attachments: Vec<Attachment>,
    task_ref: Option<TaskReference>,
}

#[derive(Deserialize)]
struct Actor {
    kind: String,
}

#[derive(Deserialize)]
struct TaskReference {
    task_id: String,
    entry_id: Option<String>,
}

impl Conversation {
    pub fn contains(&self, id: &str) -> bool {
        self.items
            .iter()
            .any(|entry| entry.id.as_deref() == Some(id))
    }

    pub fn text(&self, prepared: bool, meta: Option<&Meta>) -> String {
        if self.items.is_empty() {
            return "No Conversation entries yet.".into();
        }
        let mut text = String::new();
        for entry in &self.items {
            let actor = entry.actor_label.as_deref().unwrap_or(&entry.actor.kind);
            let content = if prepared {
                &entry.text
            } else {
                entry.commander_text.as_ref().unwrap_or(&entry.text)
            };
            let _ = writeln!(
                text,
                "#{} · {} · {} · {}\n{}",
                entry.sequence, actor, entry.kind, entry.at, content
            );
            if let Some(task) = &entry.task_ref {
                let _ = writeln!(text, "Task {}", task.task_id);
                let entry = task.entry_id.as_deref().map(|id| ("entry", id));
                if let Some(id) = &task.entry_id {
                    let _ = writeln!(text, "Task entry {id}");
                }
                if let Some(url) = web_link(
                    meta,
                    "formation",
                    &["tasks", &task.task_id],
                    entry.as_slice(),
                ) {
                    let _ = writeln!(text, "{url}");
                }
            }
            for file in &entry.attachments {
                let _ = writeln!(text, "Attachment {} · {}", file.filename, file.hash);
                if let Some(url) = web_link(
                    meta,
                    "file_store",
                    &["files", &file.hash],
                    &[("filename", &file.filename)],
                ) {
                    let _ = writeln!(text, "{url}");
                }
            }
            text.push('\n');
        }
        text
    }
}

pub fn page_path(resource: &str, lifecycle: Option<&str>, cursor: Option<&str>) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    query.append_pair("limit", "50");
    if let Some(lifecycle) = lifecycle {
        query.append_pair("lifecycle", lifecycle);
    }
    if let Some(cursor) = cursor {
        query.append_pair("cursor", cursor);
    }
    format!("{resource}?{}", query.finish())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn page_path_retains_the_lifecycle_and_encodes_the_server_cursor() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+/=?")),
            "instances?limit=50&lifecycle=ended&cursor=a%2B%2F%3D%3F"
        );
    }
}
