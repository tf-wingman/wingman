//! Config drafts, writes and readback remain bound to one selected node.

use crate::{command::Request, model::Node};
use anyhow::{Result, bail};
use reqwest::Method;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{Reference, ServiceClient, Versioned},
    operator::{Config, Setting},
    reader::Reader,
    textarea::TextArea,
};

pub enum Screen {
    Settings,
    Review,
    Drift,
    Targets,
    Choices {
        key: String,
        selected: usize,
    },
    Object {
        key: String,
        buffer: TextArea,
        focus: usize,
    },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Targets,
    SelectTarget(String),
    NextTargets,
    PreviousTargets,
    FirstTargets,
    Edit(String),
    Choose(String, String),
    Review,
    Apply,
    Retry,
    Refresh,
    Back,
    Discard,
    ObjectFocus,
    ObjectSave,
    ObjectCancel,
    Drift,
}

pub struct Reply {
    pub generation: u64,
    pub origin: String,
    pub target: String,
    pub config: Result<Versioned<Config>>,
    pub node: Result<Node>,
}

struct Accepted {
    revision: u64,
    values: BTreeMap<String, Value>,
}

pub struct State {
    pub target: Option<Reference>,
    pub node: Option<Node>,
    pub version: Option<Versioned<Config>>,
    pub draft: BTreeMap<String, Value>,
    pub selected: usize,
    pub edit_key: Option<String>,
    pub screen: Screen,
    pub reader: Reader,
    pub loading: bool,
    pub saving: bool,
    pub error: Option<String>,
    pub status: String,
    accepted: Option<Accepted>,
    origin: String,
    generation: u64,
    job: Option<JoinHandle<()>>,
}

impl Default for State {
    fn default() -> Self {
        Self {
            target: None,
            node: None,
            version: None,
            draft: BTreeMap::new(),
            selected: 0,
            edit_key: None,
            screen: Screen::Settings,
            reader: Reader::default(),
            loading: false,
            saving: false,
            error: None,
            status: String::new(),
            accepted: None,
            origin: String::new(),
            generation: 0,
            job: None,
        }
    }
}

pub fn display(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Null => "Unknown".into(),
        Value::Object(_) | Value::Array(_) => {
            serde_json::to_string_pretty(value).unwrap_or_default()
        }
        _ => value.to_string(),
    }
}

impl State {
    pub fn select(&mut self, target: Reference, node: Option<Node>) -> Result<()> {
        if self.locked() {
            bail!("Apply or discard the selected node's Config draft first");
        }
        self.reset();
        self.target = Some(target);
        self.node = node;
        Ok(())
    }

    pub fn locked(&self) -> bool {
        !self.draft.is_empty()
            || self.saving
            || self.accepted.is_some()
            || matches!(self.screen, Screen::Object { .. })
    }
    pub fn awaiting_readback(&self) -> bool {
        self.accepted.is_some()
    }

    pub fn cancel_read(&mut self) {
        self.generation += 1;
        if let Some(job) = self.job.take() {
            job.abort();
        }
        self.loading = false;
    }

    pub fn reset(&mut self) {
        self.cancel_read();
        self.target = None;
        self.node = None;
        self.version = None;
        self.draft.clear();
        self.selected = 0;
        self.edit_key = None;
        self.screen = Screen::Settings;
        self.reader = Reader::default();
        self.saving = false;
        self.accepted = None;
        self.error = None;
        self.status.clear();
        self.origin.clear();
    }

    pub fn load(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        let Some(target) = self.target.as_ref().map(|target| target.id.clone()) else {
            return;
        };
        self.cancel_read();
        self.loading = true;
        self.error = None;
        self.origin = client.base.to_string();
        let (generation, origin) = (self.generation, self.origin.clone());
        self.job = Some(tokio::spawn(async move {
            let path = {
                let mut query = url::form_urlencoded::Serializer::new(String::new());
                query.append_pair("node_id", &target);
                format!("config?{}", query.finish())
            };
            let node_path = format!("nodes/{target}");
            let (config, node) = tokio::join!(client.read(&path), client.get(&node_path));
            let _ = sender
                .send(Reply {
                    generation,
                    origin,
                    target,
                    config,
                    node,
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> bool {
        if reply.generation != self.generation
            || reply.origin != self.origin
            || self.target.as_ref().map(|target| target.id.as_str()) != Some(reply.target.as_str())
        {
            return false;
        }
        self.loading = false;
        if let Ok(node) = reply.node
            && node.id == reply.target
        {
            if let Some(target) = &mut self.target {
                target.label = Some(node.name());
            }
            self.node = Some(node);
        }
        match reply.config {
            Ok(version) => {
                if version.data.target["service"].as_str() != Some("hangar")
                    || version.data.target["id"].as_str() != Some(reply.target.as_str())
                {
                    self.error = Some("The service returned Config for a different node; the last view is retained.".into());
                    return true;
                }
                if !self.saving && self.accepted.is_none() {
                    self.draft.retain(|key, value| {
                        version
                            .data
                            .settings
                            .iter()
                            .find(|setting| &setting.key == key)
                            .is_none_or(|setting| setting.desired() != value)
                    });
                }
                self.version = Some(version);
                self.error = None;
                if let Some(accepted) = &self.accepted {
                    let version = &self.version.as_ref().unwrap().data;
                    if version.revision < accepted.revision {
                        self.error = Some(format!(
                            "Revision {} was accepted, but readback still reports revision {}. Refresh to confirm application.",
                            accepted.revision, version.revision
                        ));
                    } else if version.revision == accepted.revision
                        && accepted.values.iter().any(|(key, value)| {
                            version
                                .settings
                                .iter()
                                .find(|setting| &setting.key == key)
                                .is_none_or(|setting| {
                                    setting.effective != *value && setting.pending != *value
                                })
                        })
                    {
                        self.error = Some("The accepted revision was observed, but its changed values are not yet confirmed. Refresh readback.".into());
                    } else {
                        self.status = if version.revision == accepted.revision {
                            if version
                                .settings
                                .iter()
                                .any(|setting| !setting.pending.is_null())
                            {
                                format!(
                                    "Config read back · revision {} · restart pending",
                                    version.revision
                                )
                            } else {
                                format!(
                                    "Config applied and read back · revision {}",
                                    version.revision
                                )
                            }
                        } else {
                            format!(
                                "Accepted revision {}; current revision {} supersedes it. Inspect the current values.",
                                accepted.revision, version.revision
                            )
                        };
                        self.accepted = None;
                        self.draft.clear();
                        self.screen = Screen::Settings;
                    }
                }
            }
            Err(error) => {
                self.error = Some(format!(
                    "Config read failed: {error:#}. Last observed values are retained."
                ))
            }
        }
        true
    }

    pub fn setting(&self, index: usize) -> Option<&Setting> {
        self.version.as_ref()?.data.settings.get(index)
    }

    pub fn setting_key(&self, key: &str) -> Option<&Setting> {
        self.version
            .as_ref()?
            .data
            .settings
            .iter()
            .find(|setting| setting.key == key)
    }

    pub fn set_key(&mut self, key: &str, text: &str) -> Result<()> {
        let index = self
            .version
            .as_ref()
            .and_then(|version| {
                version
                    .data
                    .settings
                    .iter()
                    .position(|setting| setting.key == key)
            })
            .ok_or_else(|| anyhow::anyhow!("This setting is no longer available"))?;
        self.set(index, text)
    }

    pub fn value_key(&self, key: &str) -> String {
        self.setting_key(key)
            .map(|setting| display(self.draft.get(key).unwrap_or_else(|| setting.desired())))
            .unwrap_or_default()
    }

    pub fn value(&self, index: usize) -> String {
        self.setting(index)
            .map(|setting| {
                display(
                    self.draft
                        .get(&setting.key)
                        .unwrap_or_else(|| setting.desired()),
                )
            })
            .unwrap_or_default()
    }

    pub fn set(&mut self, index: usize, text: &str) -> Result<()> {
        if self.saving || self.accepted.is_some() {
            bail!("Resolve the original Config write and readback before editing");
        }
        let setting = self
            .setting(index)
            .ok_or_else(|| anyhow::anyhow!("Load Config before editing"))?;
        let value = setting.parse(text)?;
        let (key, unchanged) = (setting.key.clone(), value == *setting.desired());
        if unchanged {
            self.draft.remove(&key);
        } else {
            self.draft.insert(key, value);
        }
        self.error = None;
        self.status.clear();
        Ok(())
    }

    pub fn discard(&mut self) -> Result<()> {
        if self.saving || self.accepted.is_some() {
            bail!("The Config write must be reconciled before discarding");
        }
        self.draft.clear();
        self.error = None;
        self.status.clear();
        self.screen = Screen::Settings;
        Ok(())
    }

    pub fn request(&self, client: ServiceClient) -> Result<Request> {
        if self.loading || self.saving || self.accepted.is_some() || self.error.is_some() {
            bail!("Refresh and resolve Config before applying");
        }
        if self.draft.is_empty() {
            bail!("No Config changes to apply");
        }
        let version = self
            .version
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("Load Config before applying"))?;
        if self.target.as_ref().map(|target| target.id.as_str())
            != version.data.target["id"].as_str()
            || client.base.as_str() != self.origin
        {
            bail!("Config belongs to a different target or endpoint");
        }
        let etag = version
            .etag
            .clone()
            .ok_or_else(|| anyhow::anyhow!("Refresh Config's revision tag"))?;
        for (key, value) in &self.draft {
            let setting = version
                .data
                .settings
                .iter()
                .find(|setting| &setting.key == key)
                .ok_or_else(|| anyhow::anyhow!("A drafted setting is no longer available"))?;
            setting.parse(&display(value))?;
        }
        Ok(Request::new(
            client,
            Method::PATCH,
            "config".into(),
            json!({"actor": {"kind": "commander"},
            "target": version.data.target, "changes": self.draft}),
            Some(etag),
        ))
    }

    pub fn acknowledged(&mut self, result: &Value) -> Result<()> {
        let target = self
            .target
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("No Config target"))?;
        if result["target"]["id"].as_str() != Some(target.id.as_str())
            || result["target"]["service"].as_str() != Some("hangar")
        {
            bail!("The Config acknowledgement belongs to a different target");
        }
        let revision = result["revision"]
            .as_u64()
            .ok_or_else(|| anyhow::anyhow!("The Config acknowledgement has no revision"))?;
        self.saving = false;
        self.accepted = Some(Accepted {
            revision,
            values: self.draft.clone(),
        });
        self.status = format!("Config revision {revision} accepted; confirming readback…");
        self.error = None;
        Ok(())
    }

    pub fn review(&self) -> String {
        let mut text = format!(
            "Target: {}\nNode ID: {}\n",
            self.target
                .as_ref()
                .and_then(|target| target.label.as_deref())
                .unwrap_or("Unknown"),
            self.target
                .as_ref()
                .map(|target| target.id.as_str())
                .unwrap_or("Not selected")
        );
        if let Some(version) = &self.version {
            text.push_str(&format!(
                "Revision: {} · observed {}\n",
                version.data.revision, version.data.observed_at
            ));
            for (key, value) in &self.draft {
                if let Some(setting) = version
                    .data
                    .settings
                    .iter()
                    .find(|setting| &setting.key == key)
                {
                    text.push_str(&format!(
                        "\n{} ({key})\nEffective: {}\nDraft: {}{}\n",
                        setting.label,
                        display(&setting.effective),
                        display(value),
                        if setting.restart_required {
                            "\nRestart required"
                        } else {
                            ""
                        }
                    ));
                    if !setting.pending.is_null() {
                        text.push_str(&format!("Current pending: {}\n", display(&setting.pending)));
                    }
                }
            }
        }
        text
    }
}

impl Drop for State {
    fn drop(&mut self) {
        self.cancel_read();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use wingman_terminal::profile::Service;

    fn client() -> ServiceClient {
        ServiceClient::new(
            "https://hangar.example/prefix/api/v1",
            Service::Hangar,
            None,
        )
        .unwrap()
    }

    fn fixture() -> Value {
        serde_json::from_str(include_str!("../tests/fixtures/directory.json")).unwrap()
    }

    fn version(revision: u64, heartbeat: u64) -> Versioned<Config> {
        let mut value = fixture()["configs"][0].clone();
        value["revision"] = json!(revision);
        value["settings"][0]["effective"] = json!(heartbeat);
        Versioned {
            data: serde_json::from_value(value).unwrap(),
            etag: Some(format!("\"config-{revision}\"")),
        }
    }

    fn observed() -> State {
        let value = fixture();
        let mut state = State::default();
        state
            .select(
                Reference {
                    id: value["nodes"]["items"][0]["id"].as_str().unwrap().into(),
                    label: Some("owner@atlantis".into()),
                },
                None,
            )
            .unwrap();
        state.origin = client().base.to_string();
        state.accept(reply(&state, Ok(version(1, 10))));
        state
    }

    fn reply(state: &State, config: Result<Versioned<Config>>) -> Reply {
        Reply {
            generation: state.generation,
            origin: state.origin.clone(),
            target: state.target.as_ref().unwrap().id.clone(),
            config,
            node: Ok(serde_json::from_value(fixture()["nodes"]["items"][0].clone()).unwrap()),
        }
    }

    #[test]
    fn drafts_and_commands_stay_bound_to_the_selected_node_endpoint_and_revision() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        state.set(1, "{\"telegram\": \"commander\"}").unwrap();
        let request = state.request(client()).unwrap();
        assert_eq!(request.body["target"], version(1, 10).data.target);
        assert_eq!(
            request.body["changes"],
            json!({"heartbeat_interval": 13, "commander_handles": {"telegram": "commander"}})
        );
        assert_eq!(request.etag.as_deref(), Some("\"config-1\""));
        assert!(
            state
                .select(
                    Reference {
                        id: "another-node".into(),
                        label: None
                    },
                    None
                )
                .is_err()
        );
        assert!(
            state
                .request(
                    ServiceClient::new("https://other.example/api/v1", Service::Hangar, None)
                        .unwrap()
                )
                .is_err()
        );
    }

    #[test]
    fn field_edits_follow_setting_keys_when_a_fresh_response_reorders_fields() {
        let mut state = observed();
        state.version.as_mut().unwrap().data.settings.swap(0, 1);
        state.set_key("heartbeat_interval", "13").unwrap();
        assert_eq!(
            state.draft,
            BTreeMap::from([("heartbeat_interval".into(), json!(13))])
        );
        assert!(!state.draft.contains_key("commander_handles"));
    }

    #[test]
    fn stale_or_mismatched_config_cannot_replace_the_selected_nodes_record() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        let mut stale = reply(&state, Ok(version(8, 15)));
        stale.generation += 1;
        assert!(!state.accept(stale));
        let mut wrong = version(8, 15);
        wrong.data.target["id"] = json!("wrong-node");
        assert!(state.accept(reply(&state, Ok(wrong))));
        assert_eq!(state.version.as_ref().unwrap().data.revision, 1);
        assert_eq!(state.value(0), "13");
        assert!(state.error.as_deref().unwrap().contains("different node"));
    }

    #[test]
    fn accepted_writes_need_their_revision_and_values_read_back_before_release() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        state
            .acknowledged(&json!({"target": version(1, 10).data.target, "revision": 2}))
            .unwrap();
        state.accept(reply(&state, Ok(version(1, 10))));
        assert!(state.awaiting_readback());
        assert!(state.discard().is_err());
        state.accept(reply(&state, Ok(version(2, 10))));
        assert!(state.awaiting_readback());
        state.accept(reply(&state, Ok(version(2, 13))));
        assert!(!state.locked());
        assert!(state.status.contains("applied and read back"));
        assert_eq!(state.value(0), "13");
    }

    #[test]
    fn pending_restart_is_confirmed_without_claiming_the_new_value_is_effective() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        state
            .acknowledged(&json!({"target": version(1, 10).data.target, "revision": 2}))
            .unwrap();
        let mut pending = version(2, 10);
        pending.data.settings[0].pending = json!(13);
        pending.data.settings[0].restart_required = true;
        state.accept(reply(&state, Ok(pending)));
        assert!(!state.locked());
        assert!(state.status.contains("restart pending"));
        assert_eq!(state.setting(0).unwrap().effective, json!(10));
    }

    #[test]
    fn newer_readback_reports_supersession_and_does_not_claim_the_old_value_is_current() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        state
            .acknowledged(&json!({"target": version(1, 10).data.target, "revision": 2}))
            .unwrap();
        state.accept(reply(&state, Ok(version(3, 17))));
        assert!(!state.locked());
        assert!(state.status.contains("supersedes"));
        assert_eq!(state.value(0), "17");
    }

    #[test]
    fn read_failures_retain_observed_values_and_drafts_and_reset_rejects_queued_reads() {
        let mut state = observed();
        state.set(0, "13").unwrap();
        state.accept(reply(&state, Err(anyhow::anyhow!("node unreachable"))));
        assert_eq!(state.version.as_ref().unwrap().data.revision, 1);
        assert_eq!(state.value(0), "13");
        let queued = reply(&state, Ok(version(9, 90)));
        state.discard().unwrap();
        state.select(state.target.clone().unwrap(), None).unwrap();
        assert!(!state.accept(queued));
        assert!(state.version.is_none());
    }
}
