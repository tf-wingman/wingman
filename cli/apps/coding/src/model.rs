//! Hangar records displayed in the fleet and Conversation views.

use serde::Deserialize;
use std::fmt::Write as _;
use wingman_client::{
    api::{Meta, Reference, web_link},
    coding::transcript::{Entry, Transcript, format_reply},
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
    #[serde(default)]
    pub effort: String,
    pub status: String,
    pub reachability: String,
    pub project_id: Option<String>,
    pub conversation_id: Option<String>,
}

pub fn label(reference: &Reference) -> &str {
    reference.label.as_deref().unwrap_or(&reference.id)
}

pub type Conversation = Transcript;

pub fn transcript_text(transcript: &Transcript, details: bool, meta: Option<&Meta>) -> String {
    if transcript.items.is_empty() {
        return "No messages yet.".into();
    }
    let mut text = String::new();
    for row in transcript.rows() {
        if !details && row[0].activity() {
            let _ = writeln!(text, "  ▸ Activity ({}) · p to expand\n", row.len());
            continue;
        }
        for entry in row {
            write_entry(&mut text, entry, details, meta);
        }
    }
    text
}

fn write_entry(text: &mut String, entry: &Entry, details: bool, meta: Option<&Meta>) {
    let name = if entry.prompt() {
        "You"
    } else if entry.reply() {
        entry.actor_label.as_deref().unwrap_or("Assistant")
    } else {
        &entry.kind
    };
    if details {
        let _ = writeln!(text, "{name} · #{} · {}", entry.sequence, entry.at);
    } else {
        let marker = if entry.prompt() { "› " } else { "" };
        let _ = writeln!(text, "{marker}{name}");
    }
    if entry.reply() && !details {
        let _ = writeln!(text, "{}", format_reply(entry.content(), false));
    } else {
        let _ = writeln!(text, "{}", entry.content());
    }
    if let Some(prepared) = entry.prepared() {
        if details {
            let _ = writeln!(text, "Prepared input\n{prepared}");
        } else {
            let _ = writeln!(text, "  ▸ Prepared input · p to expand");
        }
    }
    if let Some(task) = &entry.task_ref {
        let entry = task.entry_id.as_deref().map(|id| ("entry", id));
        let url = web_link(
            meta,
            "formation",
            &["tasks", &task.task_id],
            entry.as_slice(),
        );
        let _ = writeln!(
            text,
            "Task {}",
            url.as_ref()
                .map_or(task.task_id.as_str(), |url| url.as_str())
        );
    }
    for file in &entry.attachments {
        let url = web_link(
            meta,
            "file_store",
            &["files", &file.hash],
            &[("filename", &file.filename)],
        );
        let _ = writeln!(
            text,
            "Attachment · {}{}",
            file.filename,
            url.map(|url| format!(" · {url}")).unwrap_or_default()
        );
    }
    text.push('\n');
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
