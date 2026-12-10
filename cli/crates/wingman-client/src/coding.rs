//! Native desktop and terminal share these Coding API operations.

pub mod transcript;
pub mod work;

use crate::api::{Method, Page, ServiceClient};
use anyhow::{Context, Result, bail};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::collections::HashMap;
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
    pub work: Option<work::WorkSummary>,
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
    #[serde(default)]
    pub default_model: String,
    #[serde(default)]
    pub default_effort: String,
    pub compatible_template_ids: Vec<String>,
    pub retired_at: Option<String>,
}

pub fn model_name(id: &str) -> String {
    let name = id.rsplit('/').next().unwrap_or(id);
    name.split('-')
        .map(|word| {
            if word.eq_ignore_ascii_case("gpt") {
                return "GPT".into();
            }
            let mut chars = word.chars();
            chars.next().map_or_else(String::new, |first| {
                first.to_uppercase().chain(chars).collect()
            })
        })
        .collect::<Vec<_>>()
        .join(" ")
        .replacen("GPT ", "GPT-", 1)
}

pub fn tool_name(connector: &str) -> &str {
    match connector {
        "codex" => "Codex",
        "opencode" => "OpenCode",
        "claude_code" => "Claude Code",
        _ => connector,
    }
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct Selection {
    pub model: String,
    pub effort: String,
}

#[derive(Clone, Deserialize)]
pub struct ModelChoice {
    pub model: String,
    pub efforts: Vec<String>,
}

#[derive(Deserialize)]
pub struct Tool {
    connector: String,
    models: Vec<ModelChoice>,
}

impl Harness {
    pub fn name_in_picker(&self) -> String {
        format!("{} · {}", tool_name(&self.connector), self.name)
    }

    pub fn defaults(&self) -> Selection {
        Selection {
            model: self.default_model.clone(),
            effort: self.default_effort.clone(),
        }
    }
}

pub async fn tools(client: &ServiceClient, node_id: &str) -> Result<Vec<Tool>> {
    let query = url::form_urlencoded::Serializer::new(String::new())
        .append_pair("node_id", node_id)
        .finish();
    client.get(&format!("coding-tools?{query}")).await
}

pub fn model_choices(tools: &[Tool], connector: &str, current: &Selection) -> Vec<ModelChoice> {
    let mut choices = tools
        .iter()
        .find(|tool| tool.connector == connector)
        .map(|tool| tool.models.clone())
        .unwrap_or_default();
    if let Some(choice) = choices
        .iter_mut()
        .find(|choice| choice.model == current.model)
    {
        if !current.effort.is_empty() && !choice.efforts.contains(&current.effort) {
            choice.efforts.push(current.effort.clone());
        }
    } else if !current.model.is_empty() && !current.effort.is_empty() {
        choices.insert(
            0,
            ModelChoice {
                model: current.model.clone(),
                efforts: vec![current.effort.clone()],
            },
        );
    }
    choices.retain(|choice| !choice.efforts.is_empty());
    choices
}

impl ModelChoice {
    pub fn effort_index(&self, preferred: &str) -> usize {
        self.efforts
            .iter()
            .position(|effort| effort == preferred)
            .or_else(|| {
                self.efforts
                    .iter()
                    .position(|effort| effort == "default" || effort == "medium")
            })
            .unwrap_or(0)
    }
}

#[derive(Clone)]
pub struct SettingsCommand {
    instance: String,
    etag: String,
    key: Uuid,
    selection: Selection,
}

impl SettingsCommand {
    pub fn new(instance: String, etag: String, selection: Selection) -> Self {
        Self {
            instance,
            etag,
            key: Uuid::new_v4(),
            selection,
        }
    }

    pub async fn send<T: serde::de::DeserializeOwned>(&self, client: &ServiceClient) -> Result<T> {
        client.command(
            Method::PATCH,
            &format!("instances/{}/settings", self.instance),
            &json!({"actor": {"kind": "commander"}, "model": self.selection.model, "effort": self.selection.effort}),
            &self.key.to_string(),
            Some(&self.etag),
        ).await
    }
}

pub struct DirectCatalog {
    pub group_id: String,
    pub nodes: Vec<Node>,
    pub templates: Vec<Template>,
    pub harnesses: Vec<Harness>,
    by_node: HashMap<String, Vec<Tool>>,
}

impl DirectCatalog {
    pub async fn load(client: &ServiceClient) -> Result<Self> {
        let (mut nodes, groups, mut templates, mut harnesses) = tokio::try_join!(
            directory::<Node>(client, "nodes"),
            directory::<Group>(client, "groups"),
            directory::<Template>(client, "templates"),
            directory::<Harness>(client, "harnesses"),
        )?;
        let group = groups
            .into_iter()
            .find(|group| {
                group.base_group == "direct"
                    && group.origin == "built_in"
                    && group.retired_at.is_none()
            })
            .context("Hangar has no built-in Direct Coding group")?;
        nodes.retain(|node| node.retired_at.is_none() && node.reachability == "reachable");
        harnesses.retain(|harness| harness.retired_at.is_none());
        templates.retain(|template| {
            template.retired_at.is_none()
                && group.compatible_template_ids.contains(&template.id)
                && harnesses
                    .iter()
                    .any(|harness| harness.compatible_template_ids.contains(&template.id))
        });
        let mut by_node = HashMap::new();
        for node in &nodes {
            if let Ok(choices) = tools(client, &node.id).await {
                by_node.insert(node.id.clone(), choices);
            }
        }
        Ok(Self {
            group_id: group.id,
            nodes,
            templates,
            harnesses,
            by_node,
        })
    }

    pub fn models(&self, node: &Node, harness: &Harness) -> Vec<ModelChoice> {
        model_choices(
            self.by_node
                .get(&node.id)
                .map(Vec::as_slice)
                .unwrap_or_default(),
            &harness.connector,
            &harness.defaults(),
        )
    }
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
    #[serde(flatten)]
    pub settings: Option<Selection>,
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
