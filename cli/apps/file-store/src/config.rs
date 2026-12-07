//! Remote configuration drafts and commands stay bound to their original target.

use crate::app::Message;
use anyhow::Result;
use serde_json::{Value, json};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{ApiFailure, ServiceClient, Versioned},
    operator::{Config, PendingCommand, integer_change},
};

pub const KEY: &str = "preview_byte_cap";

#[derive(Default)]
pub struct ConfigState {
    pub version: Option<Versioned<Config>>,
    pub draft: Option<String>,
    pub pending: Option<PendingCommand>,
    pub error: Option<String>,
    pub busy: bool,
    pub accepted_revision: Option<u64>,
    generation: u64,
    read: Option<JoinHandle<()>>,
    write: Option<JoinHandle<()>>,
}

impl ConfigState {
    pub fn value(&self) -> String {
        self.draft.clone().unwrap_or_else(|| {
            self.version
                .as_ref()
                .and_then(|version| {
                    version
                        .data
                        .settings
                        .iter()
                        .find(|setting| setting.key == KEY)
                })
                .map(|setting| {
                    if setting.pending.is_null() {
                        &setting.effective
                    } else {
                        &setting.pending
                    }
                })
                .unwrap_or(&Value::Null)
                .to_string()
        })
    }

    pub fn load(&mut self, client: ServiceClient, sender: mpsc::Sender<Message>) {
        self.generation += 1;
        if let Some(read) = self.read.take() {
            read.abort();
        }
        let generation = self.generation;
        self.read = Some(tokio::spawn(async move {
            let result = client.read("config").await;
            let _ = sender.send(Message::ConfigLoaded(generation, result)).await;
        }));
    }

    pub fn loaded(&mut self, generation: u64, result: Result<Versioned<Config>>) {
        if generation != self.generation {
            return;
        }
        match result {
            Ok(version) => {
                if let (Some(revision), Some(command)) = (self.accepted_revision, &self.pending) {
                    if version.data.target != command.body["target"] {
                        self.error = Some(
                            "Awaiting confirmation: readback came from another target.".into(),
                        );
                        return;
                    }
                    let observed = version.data.revision;
                    let requested = &command.body["changes"][KEY];
                    let confirmed = version.data.settings.iter().any(|s| {
                        s.key == KEY && (&s.effective == requested || &s.pending == requested)
                    });
                    if observed < revision || (observed == revision && !confirmed) {
                        self.error = Some(format!(
                            "Readback shows revision {observed} and does not confirm the requested value."
                        ));
                    } else {
                        self.error = (observed > revision).then(|| {
                            format!("Revision {revision} was superseded by revision {observed}.")
                        });
                        self.draft = None;
                        self.pending = None;
                        self.accepted_revision = None;
                    }
                }
                self.version = Some(version);
            }
            Err(error) => self.error = Some(format!("Read failed: {error:#}")),
        }
    }

    pub fn edit(&mut self, value: String) -> Result<()> {
        let config = self
            .version
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("Load Config before editing"))?;
        integer_change(&config.data, KEY, &value)?;
        self.draft = Some(value);
        self.error = None;
        Ok(())
    }

    pub fn apply(&mut self, client: ServiceClient, sender: mpsc::Sender<Message>) -> Result<()> {
        if self.accepted_revision.is_some() {
            self.load(client, sender);
            return Ok(());
        }
        if self.busy {
            return Ok(());
        }
        if self.pending.is_none() {
            let version = self
                .version
                .as_ref()
                .ok_or_else(|| anyhow::anyhow!("Load Config first"))?;
            let value = self
                .draft
                .as_deref()
                .ok_or_else(|| anyhow::anyhow!("No remote draft to apply"))?;
            let changes = integer_change(&version.data, KEY, value)?;
            self.pending = Some(PendingCommand::config(client, "config", version, changes)?);
        }
        let pending = self.pending.as_ref().unwrap().clone();
        self.busy = true;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            let result = pending.apply().await;
            let _ = sender.send(Message::ConfigApplied(result)).await;
        }));
        Ok(())
    }

    pub fn applied(
        &mut self,
        result: Result<Value>,
        client: ServiceClient,
        sender: mpsc::Sender<Message>,
    ) {
        self.busy = false;
        match result {
            Ok(body) if body.get("state") == Some(&json!("pending")) => {
                self.error = Some(
                    "Revision recorded but awaits application. Press a to retry the same command."
                        .into(),
                )
            }
            Ok(body) => {
                let Some(command) = &self.pending else { return };
                let Some(revision) = body["revision"]
                    .as_u64()
                    .filter(|_| body["target"] == command.body["target"])
                else {
                    self.error =
                        Some("Invalid Config acknowledgement. Retry the original command.".into());
                    return;
                };
                self.accepted_revision = Some(revision);
                self.error = None;
                self.load(client, sender);
            }
            Err(error) => {
                let known_rejection = error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|error| error.status < 500);
                if known_rejection {
                    self.pending = None;
                    self.error = Some(format!(
                        "{error:#}. Draft retained; refresh and review it before applying again."
                    ));
                    self.load(client, sender);
                } else {
                    self.error = Some(format!(
                        "Outcome unknown: {error:#}. Press a to retry the original command."
                    ));
                }
            }
        }
    }
}

impl Drop for ConfigState {
    fn drop(&mut self) {
        if let Some(read) = self.read.take() {
            read.abort();
        }
        if let Some(write) = self.write.take() {
            write.abort();
        }
    }
}
