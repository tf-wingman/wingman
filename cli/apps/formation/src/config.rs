//! A dispatch edit keeps its target, revision and command identity through readback.

use anyhow::{Result, bail};
use serde_json::{Value, json};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{ApiFailure, ServiceClient, Versioned},
    operator::{Config, PendingCommand, Setting},
};

pub const KEY: &str = "dispatch_concurrency";

#[derive(Clone)]
pub struct Reviewed {
    pub command: PendingCommand,
    pub revision: u64,
    pub value: Value,
}
pub enum Reply {
    Read {
        generation: u64,
        origin: String,
        target: String,
        result: Result<Versioned<Config>>,
    },
    Write {
        key: String,
        result: Result<Value>,
    },
}
struct Accepted {
    revision: u64,
    value: Value,
}
#[derive(Default)]
pub struct State {
    pub target: Option<String>,
    pub version: Option<Versioned<Config>>,
    pub draft: Option<Value>,
    pub review: Option<Reviewed>,
    pub pending: Option<Reviewed>,
    pub loading: bool,
    pub busy: bool,
    pub error: Option<String>,
    pub status: String,
    accepted: Option<Accepted>,
    origin: String,
    generation: u64,
    read: Option<JoinHandle<()>>,
    write: Option<JoinHandle<()>>,
}
impl State {
    pub fn locked(&self) -> bool {
        self.draft.is_some() || self.resolving()
    }
    pub fn resolving(&self) -> bool {
        self.pending.is_some() || self.accepted.is_some() || self.busy
    }
    pub fn awaiting_readback(&self) -> bool {
        self.accepted.is_some()
    }
    pub fn cancel_read(&mut self) {
        self.generation = self.generation.wrapping_add(1);
        if let Some(read) = self.read.take() {
            read.abort();
        }
        self.loading = false;
    }
    pub fn reset(&mut self) -> Result<()> {
        if self.locked() {
            bail!("Resolve or discard the original Formation Config edit first");
        }
        self.cancel_read();
        self.target = None;
        self.version = None;
        self.review = None;
        self.origin.clear();
        self.error = None;
        self.status.clear();
        Ok(())
    }
    fn bind(&mut self, client: &ServiceClient, target: &str) -> Result<()> {
        if self.origin != client.base.as_str() || self.target.as_deref() != Some(target) {
            self.reset()?;
            self.origin = client.base.to_string();
            self.target = Some(target.into());
        }
        Ok(())
    }
    pub fn load(
        &mut self,
        client: ServiceClient,
        target: &str,
        sender: mpsc::Sender<Reply>,
    ) -> Result<()> {
        self.bind(&client, target)?;
        if self.pending.is_some() || self.busy {
            bail!("Retry the original Config command before refreshing");
        }
        self.cancel_read();
        self.loading = true;
        self.error = None;
        let (generation, origin, target) =
            (self.generation, self.origin.clone(), target.to_owned());
        self.read = Some(tokio::spawn(async move {
            let result = client.read("config").await;
            let _ = sender
                .send(Reply::Read {
                    generation,
                    origin,
                    target,
                    result,
                })
                .await;
        }));
        Ok(())
    }
    pub fn setting(&self) -> Option<&Setting> {
        self.version
            .as_ref()?
            .data
            .settings
            .iter()
            .find(|setting| setting.key == KEY)
    }
    pub fn value(&self) -> String {
        self.draft
            .as_ref()
            .or_else(|| self.setting().map(Setting::desired))
            .unwrap_or(&Value::Null)
            .to_string()
    }
    pub fn edit(&mut self, value: &str) -> Result<()> {
        if self.resolving() || self.loading {
            bail!("Finish the current Config operation before editing");
        }
        let setting = self
            .setting()
            .ok_or_else(|| anyhow::anyhow!("Load Config before editing"))?;
        let value = setting.parse(value)?;
        self.draft = (setting.desired() != &value).then_some(value);
        self.review = None;
        self.error = None;
        self.status.clear();
        Ok(())
    }
    pub fn review(&mut self, client: ServiceClient) -> Result<()> {
        if self.resolving() || self.loading {
            bail!("Finish the current Config operation before review");
        }
        if client.base.as_str() != self.origin {
            bail!("Reload Config for this endpoint before review");
        }
        let version = self
            .version
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("Load Config first"))?;
        let value = self
            .draft
            .clone()
            .ok_or_else(|| anyhow::anyhow!("No Config changes to review"))?;
        self.review = Some(Reviewed {
            command: PendingCommand::config(client, "config", version, json!({KEY: value}))?,
            revision: version.data.revision,
            value,
        });
        self.error = None;
        self.status.clear();
        Ok(())
    }
    pub fn apply(&mut self, sender: mpsc::Sender<Reply>) -> Result<()> {
        if self.busy {
            return Ok(());
        }
        if self.accepted.is_some() || self.loading {
            bail!("Read back the accepted Config revision first");
        }
        if self.pending.is_none() {
            self.pending = Some(self.review.take().ok_or_else(|| {
                anyhow::anyhow!("Review the current target and changed key before Apply")
            })?);
        }
        let request = self.pending.as_ref().unwrap().command.clone();
        self.cancel_read();
        self.busy = true;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            let result = request.apply().await;
            let _ = sender
                .send(Reply::Write {
                    key: request.key,
                    result,
                })
                .await;
        }));
        Ok(())
    }
    pub fn discard(&mut self) -> Result<()> {
        if self.resolving() {
            bail!("Resolve the original Config command and readback before discarding");
        }
        self.draft = None;
        self.review = None;
        self.error = None;
        self.status = "Config draft discarded".into();
        Ok(())
    }
    pub fn accept(&mut self, reply: Reply, sender: mpsc::Sender<Reply>) -> bool {
        match reply {
            Reply::Read {
                generation,
                origin,
                target,
                result,
            } if generation == self.generation
                && origin == self.origin
                && self.target.as_ref() == Some(&target) =>
            {
                self.loading = false;
                if let Some(read) = self.read.take() {
                    read.abort();
                }
                if let Err(error) = result.and_then(|version| self.install(version)) {
                    self.error = Some(format!(
                        "{error:#}. Last observed values and draft retained."
                    ));
                }
                true
            }
            Reply::Write { key, result }
                if self
                    .pending
                    .as_ref()
                    .is_some_and(|pending| pending.command.key == key) =>
            {
                self.busy = false;
                if let Some(write) = self.write.take() {
                    write.abort();
                }
                let request = self.pending.as_ref().unwrap().clone();
                match result {
                    Ok(body) if body["state"] == "pending" => {
                        self.error = Some(
                            "Command recorded; retry the same command to resolve its outcome."
                                .into(),
                        );
                    }
                    Ok(body) => match accepted(&request, &body) {
                        Ok(value) => {
                            self.accepted = Some(value);
                            self.pending = None;
                            self.status = "Config accepted; waiting for readback".into();
                            self.read_after(&request, sender);
                        }
                        Err(error) => {
                            self.error = Some(format!(
                                "{error:#}. Outcome uncertain; retry the original command."
                            ))
                        }
                    },
                    Err(error) => {
                        if error
                            .downcast_ref::<ApiFailure>()
                            .is_some_and(|error| error.status < 500)
                        {
                            self.pending = None;
                            self.review = None;
                            self.status = format!(
                                "{error:#}. Draft retained; review the current server values before applying again."
                            );
                            self.read_after(&request, sender);
                        } else {
                            self.error = Some(format!(
                                "Outcome uncertain: {error:#}. Retry the original command."
                            ));
                        }
                    }
                }
                true
            }
            _ => false,
        }
    }
    fn read_after(&mut self, request: &Reviewed, sender: mpsc::Sender<Reply>) {
        let target = self.target.clone().unwrap();
        if let Err(error) = self.load(request.command.client.clone(), &target, sender) {
            self.error = Some(format!("{error:#}"));
        }
    }
    fn install(&mut self, version: Versioned<Config>) -> Result<()> {
        if version.data.target["service"] != "formation"
            || version.data.target["id"].as_str() != self.target.as_deref()
        {
            bail!("Config belongs to a different service or deployment");
        }
        if self
            .version
            .as_ref()
            .is_some_and(|old| old.data.revision > version.data.revision)
        {
            bail!("Config readback is older than the last observed revision");
        }
        if let Some(review) = &self.review
            && (version.data.revision != review.revision
                || version.etag.as_deref() != Some(&review.command.etag))
        {
            self.review = None;
            self.status =
                "Config changed; review the retained draft against the current values.".into();
        }
        let confirmed = if let Some(accepted) = &self.accepted {
            if version.data.revision < accepted.revision {
                Some(Err(format!(
                    "Revision {} was accepted; readback still shows revision {}. Refresh readback",
                    accepted.revision, version.data.revision
                )))
            } else if version.data.revision == accepted.revision
                && !version.data.settings.iter().any(|setting| {
                    setting.key == KEY
                        && (setting.effective == accepted.value
                            || setting.pending == accepted.value)
                })
            {
                Some(Err("The accepted revision does not yet confirm the changed value. Refresh readback".into()))
            } else {
                Some(Ok(if version.data.revision > accepted.revision {
                    format!(
                        "Accepted revision {}; current revision {} supersedes it. Inspect the current values.",
                        accepted.revision, version.data.revision
                    )
                } else if version
                    .data
                    .settings
                    .iter()
                    .any(|setting| setting.key == KEY && !setting.pending.is_null())
                {
                    format!(
                        "Config read back · revision {} · restart pending",
                        version.data.revision
                    )
                } else {
                    format!(
                        "Config applied and read back · revision {}",
                        version.data.revision
                    )
                }))
            }
        } else {
            None
        };
        self.version = Some(version);
        self.error = None;
        match confirmed {
            Some(Ok(status)) => {
                self.status = status;
                self.accepted = None;
                self.draft = None;
                self.review = None;
            }
            Some(Err(error)) => self.error = Some(error),
            None => {}
        }
        Ok(())
    }
}
impl Drop for State {
    fn drop(&mut self) {
        self.cancel_read();
        if let Some(write) = self.write.take() {
            write.abort();
        }
    }
}
fn accepted(request: &Reviewed, body: &Value) -> Result<Accepted> {
    if body["target"] != request.command.body["target"] {
        bail!("Config acknowledgement identifies another target");
    }
    let revision = body["revision"]
        .as_u64()
        .filter(|revision| *revision > request.revision)
        .ok_or_else(|| anyhow::anyhow!("Config acknowledgement lacks the accepted revision"))?;
    let result = body["results"]
        .as_array()
        .and_then(|results| results.iter().find(|result| result["key"] == KEY))
        .ok_or_else(|| anyhow::anyhow!("Config acknowledgement omitted the changed key"))?;
    if !matches!(
        result["state"].as_str(),
        Some("applied" | "pending_restart")
    ) || result["effective"] != request.value && result["pending"] != request.value
    {
        bail!("Config acknowledgement does not confirm the requested value");
    }
    Ok(Accepted {
        revision,
        value: request.value.clone(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use wingman_terminal::profile::Service;
    fn client(host: &str) -> ServiceClient {
        ServiceClient::new(host, Service::Formation, None).unwrap()
    }
    fn version(revision: u64, value: u64) -> Versioned<Config> {
        Versioned { etag: Some(format!("\"config-{revision}\"")), data: serde_json::from_value(json!({
            "target": {"service":"formation", "id":"deployment"}, "revision": revision,
            "observed_at": "2026-12-07T03:00:00Z", "drift": null,
            "settings": [{"key":KEY,"label":"Dispatch concurrency","type":"integer","effective":value,
                "pending": null,"mutable":true,"restart_required":false,"min":1,"max":256}]
        })).unwrap() }
    }
    fn state() -> State {
        let mut state = State::default();
        state
            .bind(&client("https://formation.example/api/v1"), "deployment")
            .unwrap();
        state.install(version(1, 8)).unwrap();
        state.edit("12").unwrap();
        state
            .review(client("https://formation.example/api/v1"))
            .unwrap();
        state
    }
    fn read(state: &State, version: Versioned<Config>) -> Reply {
        Reply::Read {
            generation: state.generation,
            origin: state.origin.clone(),
            target: state.target.clone().unwrap(),
            result: Ok(version),
        }
    }
    fn acknowledgement(target: &str, revision: u64, value: u64) -> Value {
        json!({"target":{"service":"formation","id":target},"revision":revision,
            "results":[{"key":KEY,"state":"applied","effective":value,"pending":null}]})
    }
    #[tokio::test]
    async fn uncertain_or_pending_commands_reuse_the_exact_request_and_cannot_change_target() {
        let (sender, _) = mpsc::channel(8);
        let mut state = state();
        state.apply(sender.clone()).unwrap();
        let original = state.pending.as_ref().unwrap().clone();
        state.accept(
            Reply::Write {
                key: original.command.key.clone(),
                result: Err(anyhow::anyhow!("Response lost")),
            },
            sender.clone(),
        );
        assert!(state.resolving());
        assert!(state.discard().is_err());
        assert!(
            state
                .bind(&client("https://other.example/api/v1"), "other")
                .is_err()
        );
        state.apply(sender.clone()).unwrap();
        let retry = &state.pending.as_ref().unwrap().command;
        assert_eq!(retry.key, original.command.key);
        assert_eq!(retry.etag, original.command.etag);
        assert_eq!(retry.body, original.command.body);
        assert_eq!(retry.client.base, original.command.client.base);
        state.accept(
            Reply::Write {
                key: original.command.key,
                result: Ok(json!({"state":"pending"})),
            },
            sender,
        );
        assert!(state.pending.is_some());
    }
    #[tokio::test]
    async fn wrong_acknowledgements_and_stale_or_wrong_readback_cannot_claim_application() {
        let (sender, _) = mpsc::channel(8);
        let mut state = state();
        state.apply(sender.clone()).unwrap();
        let key = state.pending.as_ref().unwrap().command.key.clone();
        assert!(!state.accept(
            Reply::Write {
                key: "old-key".into(),
                result: Ok(acknowledgement("deployment", 2, 12))
            },
            sender.clone()
        ));
        state.accept(
            Reply::Write {
                key: key.clone(),
                result: Ok(acknowledgement("other", 2, 12)),
            },
            sender.clone(),
        );
        assert!(state.pending.is_some());
        state.accept(
            Reply::Write {
                key,
                result: Ok(acknowledgement("deployment", 2, 12)),
            },
            sender.clone(),
        );
        assert!(state.awaiting_readback());
        state.accept(read(&state, version(1, 8)), sender.clone());
        assert!(state.awaiting_readback());
        state.accept(read(&state, version(2, 8)), sender.clone());
        assert!(state.awaiting_readback());
        let mut wrong = version(2, 12);
        wrong.data.target["id"] = json!("other");
        state.accept(read(&state, wrong), sender.clone());
        assert_eq!(
            state.version.as_ref().unwrap().data.settings[0].effective,
            8
        );
        state.accept(read(&state, version(2, 12)), sender);
        assert!(!state.locked());
        assert!(state.status.contains("applied and read back"));
    }
    #[tokio::test]
    async fn a_conflict_retains_the_draft_and_requires_review_of_the_new_revision() {
        let (sender, _) = mpsc::channel(8);
        let mut state = state();
        state.apply(sender.clone()).unwrap();
        let key = state.pending.as_ref().unwrap().command.key.clone();
        let mut failure: ApiFailure = serde_json::from_value(
            json!({"code":"revision_conflict","message":"Config changed","current_revision":2}),
        )
        .unwrap();
        failure.status = 412;
        state.accept(
            Reply::Write {
                key,
                result: Err(failure.into()),
            },
            sender.clone(),
        );
        state.accept(read(&state, version(2, 10)), sender.clone());
        assert_eq!(state.draft, Some(json!(12)));
        assert!(state.apply(sender).is_err());
        state
            .review(client("https://formation.example/api/v1"))
            .unwrap();
        assert_eq!(state.review.as_ref().unwrap().command.etag, "\"config-2\"");
    }
    #[tokio::test]
    async fn cancelled_reads_and_refreshed_reviews_cannot_apply_an_old_revision() {
        let (sender, _) = mpsc::channel(8);
        let mut state = state();
        let old = read(&state, version(3, 10));
        state.cancel_read();
        assert!(!state.accept(old, sender.clone()));
        state.accept(read(&state, version(2, 10)), sender.clone());
        assert!(state.review.is_none());
        assert!(state.apply(sender).is_err());
        assert!(state.edit("1.5").is_err());
        assert!(state.edit("0").is_err());
        assert!(state.edit("257").is_err());
    }
}
