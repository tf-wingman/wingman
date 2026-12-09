//! Shared Formation operations available from a Coding Conversation.

use crate::api::{Method, Reference, ServiceClient};
use crate::coding::Attachment;
use anyhow::Result;
use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;
use uuid::Uuid;

#[derive(Clone, Debug, Deserialize)]
pub struct ProjectRequest {
    pub request_id: String,
    pub project_id: String,
    pub manager_id: String,
    pub state: String,
    pub task_ids: Vec<String>,
    pub error_code: Option<String>,
}

pub async fn request_project(
    client: &ServiceClient,
    project: &str,
    key: Uuid,
    text: &str,
    attachments: &[Attachment],
) -> Result<ProjectRequest> {
    client
        .command(
            Method::POST,
            &format!("projects/{project}/requests"),
            &json!({"actor":{"kind":"commander"},
                "payload":{"comment":text,"attachments":attachments}}),
            &key.to_string(),
            None,
        )
        .await
}

#[derive(Clone, Debug, Deserialize)]
pub struct Task {
    pub id: String,
    pub project: Reference,
    pub status: String,
    pub active_role: Option<String>,
    pub roles: BTreeMap<String, Option<Assignment>>,
    pub effective_payload: TaskPayload,
    pub pause: Option<Interruption>,
    pub stop: Option<Interruption>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Assignment {
    pub agent: Reference,
}

#[derive(Clone, Debug, Deserialize)]
pub struct TaskPayload {
    pub title: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Interruption {
    pub entry_id: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Question {
    pub id: String,
    pub payload: QuestionPayload,
}

#[derive(Clone, Debug, Deserialize)]
pub struct QuestionPayload {
    pub comment: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct TaskReceipt {
    pub task_id: String,
    pub entry_id: String,
    pub status: String,
}

pub async fn annotate(
    client: &ServiceClient,
    task: &str,
    key: Uuid,
    text: &str,
    attachments: &[Attachment],
    question: Option<&str>,
) -> Result<TaskReceipt> {
    let (kind, links) = match question {
        Some(id) => ("answer", json!({"question_entry_id":id})),
        None => ("comment", json!({})),
    };
    client
        .command(
            Method::POST,
            &format!("tasks/{task}/entries"),
            &json!({"actor":{"kind":"commander"}, "kind":kind, "links":links,
                "payload":{"comment":text,"attachments":attachments}}),
            &key.to_string(),
            None,
        )
        .await
}

pub async fn change_task(
    client: &ServiceClient,
    task: &str,
    key: Uuid,
    reason: &str,
    interruption: Option<&str>,
) -> Result<TaskReceipt> {
    let mut body = json!({"actor":{"kind":"commander"}, "reason":reason});
    let action = if let Some(entry) = interruption {
        body["interruption_entry_id"] = json!(entry);
        "resumptions"
    } else {
        "stops"
    };
    client
        .command(
            Method::POST,
            &format!("tasks/{task}/{action}"),
            &body,
            &key.to_string(),
            None,
        )
        .await
}
