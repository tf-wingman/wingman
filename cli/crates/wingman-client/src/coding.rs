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
    pub created_at: String,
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
