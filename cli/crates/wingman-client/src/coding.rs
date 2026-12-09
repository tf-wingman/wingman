//! Native desktop and terminal share these Coding API operations.

use crate::api::{Method, Page, ServiceClient};
use anyhow::{Context, Result, bail};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::path::Path;
use tokio::io::{AsyncReadExt, AsyncSeekExt};
use tokio_util::io::ReaderStream;
use uuid::Uuid;

#[derive(Clone, Debug, Deserialize)]
pub struct CodingState {
    pub actions: Vec<String>,
    pub turn: Option<TurnReceipt>,
    pub task_id: Option<String>,
    #[serde(default)]
    pub requests: Vec<Decision>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct TurnReceipt {
    pub request_id: String,
    pub instance_id: String,
    pub conversation_id: String,
    pub input_entry_id: String,
    pub output_entry_id: Option<String>,
    pub state: String,
    pub error_code: Option<String>,
    pub stop_reason: Option<String>,
    pub created_at: String,
    pub project_launch: Option<ProjectLaunch>,
}

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct ProjectLaunch {
    pub project_id: String,
    pub name: String,
    pub request_id: Option<String>,
    pub delegation_state: Option<String>,
    pub delegation_error: Option<String>,
}

impl ProjectLaunch {
    pub fn delegation_status(&self) -> String {
        let state = self.delegation_state.as_deref().unwrap_or("none");
        let mut status = format!("Manager request · {}", state.replace('_', " "));
        if let Some(error) = &self.delegation_error {
            status.push_str(" · ");
            status.push_str(&error.replace('_', " "));
        }
        status
    }
}

#[derive(Clone, Debug, Deserialize)]
pub struct Decision {
    pub id: String,
    pub request_id: String,
    pub question_entry_id: String,
    pub prompt: DecisionPrompt,
    pub choice: Option<String>,
    pub answer_entry_id: Option<String>,
    pub closed: bool,
}

#[derive(Clone, Debug, Deserialize)]
pub struct DecisionPrompt {
    pub title: String,
    pub detail: String,
    pub choices: Vec<Choice>,
    #[serde(default)]
    pub allow_text: bool,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Choice {
    pub id: String,
    pub label: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct CodingSnapshot {
    #[serde(flatten)]
    pub state: CodingState,
    pub text: String,
}

pub async fn events(
    client: &ServiceClient,
    instance: &str,
    mut on_snapshot: impl FnMut(CodingSnapshot),
) -> Result<()> {
    let mut response = client
        .response(&format!("instances/{instance}/events"))
        .await?;
    let mut buffer = Vec::new();
    while let Some(chunk) = response.chunk().await? {
        buffer.extend_from_slice(&chunk);
        while let Some(end) = buffer.windows(2).position(|pair| pair == b"\n\n") {
            let frame = std::str::from_utf8(&buffer[..end]).context("Invalid Coding event")?;
            let mut kind = "";
            let mut data = "";
            for line in frame.lines() {
                if let Some(value) = line.strip_prefix("event: ") {
                    kind = value;
                }
                if let Some(value) = line.strip_prefix("data: ") {
                    data = value;
                }
            }
            if kind == "snapshot" {
                on_snapshot(serde_json::from_str(data).context("Invalid Coding snapshot")?);
            }
            if kind == "unavailable" {
                let error: crate::api::ApiFailure = serde_json::from_str(data)?;
                bail!("{}", error.message);
            }
            buffer.drain(..end + 2);
        }
        if buffer.len() > 8 * 1024 * 1024 {
            bail!("Coding event exceeds the buffer limit");
        }
    }
    bail!("Coding event stream disconnected")
}

#[derive(Clone, Debug, Deserialize)]
pub struct ControlReceipt {
    pub instance_id: String,
    pub request_id: String,
    pub action: String,
    pub state: String,
    pub input_entry_id: Option<String>,
}

pub async fn control(
    client: &ServiceClient,
    instance: &str,
    request_id: &str,
    key: Uuid,
    text: Option<&str>,
) -> Result<ControlReceipt> {
    let (action, body) = match text {
        Some(text) => ("steer", json!({"text": text})),
        None => ("interrupt", json!({})),
    };
    client
        .command(
            Method::POST,
            &format!("instances/{instance}/turns/{request_id}/{action}"),
            &body,
            &key.to_string(),
            None,
        )
        .await
}

pub async fn answer(
    client: &ServiceClient,
    instance: &str,
    request: &Decision,
    key: Uuid,
    choice: &str,
) -> Result<Decision> {
    client
        .command(
            Method::POST,
            &format!(
                "instances/{instance}/turns/{}/requests/{}/answer",
                request.request_id, request.id
            ),
            &json!({"choice": choice}),
            &key.to_string(),
            None,
        )
        .await
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Attachment {
    pub hash: String,
    pub filename: String,
}

#[derive(Clone, Debug)]
pub struct PendingInput {
    pub request_id: Uuid,
    pub text: String,
    pub attachments: Vec<Attachment>,
}

impl PendingInput {
    pub fn new(text: String, attachments: Vec<Attachment>) -> Self {
        Self {
            request_id: Uuid::new_v4(),
            text,
            attachments,
        }
    }

    pub async fn send(&self, client: &ServiceClient, instance: &str) -> Result<TurnReceipt> {
        client
            .command(
                Method::POST,
                &format!("instances/{instance}/turns"),
                &json!({"text": self.text, "attachments": self.attachments}),
                &self.request_id.to_string(),
                None,
            )
            .await
    }

    pub async fn receipt(&self, client: &ServiceClient, instance: &str) -> Result<TurnReceipt> {
        client
            .get(&format!("instances/{instance}/turns/{}", self.request_id))
            .await
    }
}

#[derive(Deserialize)]
pub struct Node {
    pub id: String,
    pub ssh: NodeAddress,
    pub reachability: String,
    pub retired_at: Option<String>,
}

#[derive(Deserialize)]
pub struct NodeAddress {
    pub user: String,
    pub host: String,
}

#[derive(Deserialize)]
pub struct Group {
    pub id: String,
    pub base_group: String,
    pub origin: String,
    pub compatible_template_ids: Vec<String>,
    pub retired_at: Option<String>,
}

#[derive(Deserialize)]
pub struct Template {
    pub id: String,
    pub name: String,
    pub retired_at: Option<String>,
}

#[derive(Deserialize)]
pub struct Harness {
    pub id: String,
    pub name: String,
    pub connector: String,
    pub compatible_template_ids: Vec<String>,
    pub retired_at: Option<String>,
}

pub async fn directory<T: serde::de::DeserializeOwned>(
    client: &ServiceClient,
    path: &str,
) -> Result<Vec<T>> {
    let mut items = Vec::new();
    let mut cursor: Option<String> = None;
    loop {
        let mut url = client.endpoint(path)?;
        url.query_pairs_mut().append_pair("limit", "100");
        if let Some(value) = &cursor {
            url.query_pairs_mut().append_pair("cursor", value);
        }
        let query = url.query().context("Missing page query")?;
        let page: Page<T> = client.get(&format!("{path}?{query}")).await?;
        items.extend(page.items);
        cursor = page.next_cursor;
        if cursor.is_none() {
            return Ok(items);
        }
    }
}

#[derive(Clone, Serialize)]
pub struct InstanceDraft {
    pub node_id: String,
    pub label: String,
    pub group_id: String,
    pub template_id: String,
    pub harness_id: String,
    pub workspace: String,
}

impl InstanceDraft {
    pub async fn create<T: serde::de::DeserializeOwned>(
        &self,
        client: &ServiceClient,
        key: Uuid,
    ) -> Result<T> {
        let mut body = serde_json::to_value(self)?;
        body["actor"] = json!({"kind": "commander"});
        client
            .command(Method::POST, "instances", &body, &key.to_string(), None)
            .await
    }
}

pub async fn upload(client: &ServiceClient, path: &Path) -> Result<Attachment> {
    let filename = path
        .file_name()
        .and_then(|name| name.to_str())
        .context("Select a file with a UTF-8 name")?;
    let mut file = tokio::fs::File::open(path).await?;
    let metadata = file.metadata().await?;
    if !metadata.is_file() {
        bail!("Select a regular file");
    }
    let mut hasher = Sha256::new();
    let mut buffer = vec![0; 64 * 1024];
    loop {
        let length = file.read(&mut buffer).await?;
        if length == 0 {
            break;
        }
        hasher.update(&buffer[..length]);
    }
    let hash = hex::encode(hasher.finalize());
    file.seek(std::io::SeekFrom::Start(0)).await?;
    let response = client
        .http
        .put(client.endpoint(&format!("files/{hash}/content"))?)
        .header("Content-Type", "application/octet-stream")
        .header("Content-Length", metadata.len())
        .body(reqwest::Body::wrap_stream(ReaderStream::new(file)))
        .send()
        .await?;
    ServiceClient::check(response).await?;
    Ok(Attachment {
        hash,
        filename: filename.to_owned(),
    })
}
