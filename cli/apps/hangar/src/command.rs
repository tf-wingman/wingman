//! An uncertain write retains its exact endpoint, body, precondition and key.

use anyhow::Result;
use reqwest::Method;
use serde_json::Value;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::api::{ApiFailure, ServiceClient};

#[derive(Clone)]
pub struct Request {
    pub client: ServiceClient,
    pub method: Method,
    pub path: String,
    pub body: Value,
    pub etag: Option<String>,
    pub key: String,
}

impl Request {
    pub fn new(
        client: ServiceClient,
        method: Method,
        path: String,
        body: Value,
        etag: Option<String>,
    ) -> Self {
        static COUNTER: AtomicU64 = AtomicU64::new(0);
        Self {
            client,
            method,
            path,
            body,
            etag,
            key: format!(
                "hangar-terminal-{}-{}-{}",
                std::process::id(),
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_nanos(),
                COUNTER.fetch_add(1, Ordering::Relaxed),
            ),
        }
    }

    async fn apply(&self) -> Result<Value> {
        self.client
            .command(
                self.method.clone(),
                &self.path,
                &self.body,
                &self.key,
                self.etag.as_deref(),
            )
            .await
    }
}

pub struct Reply {
    pub key: String,
    pub result: Result<Value>,
}

#[derive(Default)]
pub struct Command {
    pub pending: Option<Request>,
    pub busy: bool,
    pub error: Option<String>,
    pub failed_status: Option<u16>,
    job: Option<JoinHandle<()>>,
}

impl Command {
    pub fn locked(&self) -> bool {
        self.busy || self.pending.is_some()
    }

    pub fn start(&mut self, request: Request, sender: mpsc::Sender<Reply>) {
        if self.busy {
            return;
        }
        self.pending.get_or_insert(request);
        self.retry(sender);
    }

    pub fn retry(&mut self, sender: mpsc::Sender<Reply>) {
        if self.busy {
            return;
        }
        let Some(request) = self.pending.clone() else {
            return;
        };
        self.busy = true;
        self.error = None;
        self.failed_status = None;
        self.job = Some(tokio::spawn(async move {
            let result = request.apply().await;
            let _ = sender
                .send(Reply {
                    key: request.key,
                    result,
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> Option<Value> {
        if self
            .pending
            .as_ref()
            .is_none_or(|pending| pending.key != reply.key)
        {
            return None;
        }
        self.busy = false;
        match reply.result {
            Ok(value) if value.get("state").and_then(Value::as_str) == Some("pending") => {
                self.error = Some(
                    "Operation recorded; retry the same command to reconcile its outcome.".into(),
                );
                None
            }
            Ok(value) => {
                self.pending = None;
                self.error = None;
                self.failed_status = None;
                Some(value)
            }
            Err(error) => {
                let mut message = format!("{error:#}");
                if let Some(failure) = error.downcast_ref::<ApiFailure>() {
                    self.failed_status = Some(failure.status);
                    for field in &failure.fields {
                        message.push_str(&format!("\n{}: {}", field.path, field.reason));
                    }
                    for blocker in &failure.blockers {
                        message.push_str(&format!("\nBlocking reference: {blocker}"));
                    }
                    if let Some(revision) = failure.current_revision {
                        message.push_str(&format!("\nCurrent revision: {revision}"));
                    }
                    if failure.status < 500 {
                        self.pending = None;
                    }
                }
                self.error = Some(message);
                None
            }
        }
    }

    pub fn clear_error(&mut self) {
        if !self.locked() {
            self.error = None;
            self.failed_status = None;
        }
    }
}

impl Drop for Command {
    fn drop(&mut self) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use wingman_terminal::profile::Service;

    fn saved() -> Command {
        let request = Request::new(
            ServiceClient::new("https://hangar.example/api/v1", Service::Hangar, None).unwrap(),
            Method::POST,
            "nodes".into(),
            json!({"probe_id": "verified-probe"}),
            Some("\"membership-4\"".into()),
        );
        let mut command = Command::default();
        command.pending = Some(request);
        command.busy = true;
        command
    }

    #[test]
    fn lost_responses_and_pending_operations_retain_the_identical_command() {
        let mut command = saved();
        let original = command.pending.as_ref().unwrap().clone();
        command.accept(Reply {
            key: original.key.clone(),
            result: Err(anyhow::anyhow!("response lost")),
        });
        let pending = command.pending.as_ref().unwrap();
        assert_eq!(pending.key, original.key);
        assert_eq!(pending.client.base, original.client.base);
        assert_eq!(pending.body, original.body);
        assert_eq!(pending.etag, original.etag);
        command.accept(Reply {
            key: original.key.clone(),
            result: Ok(json!({"state": "pending"})),
        });
        assert!(command.locked());
        command.accept(Reply {
            key: original.key,
            result: Ok(json!({"id": "node"})),
        });
        assert!(!command.locked());
    }

    #[test]
    fn old_reply_cannot_release_a_different_command() {
        let mut command = saved();
        assert!(
            command
                .accept(Reply {
                    key: "old-key".into(),
                    result: Ok(json!({"id": "old"}))
                })
                .is_none()
        );
        assert!(command.busy);
        let key = command.pending.as_ref().unwrap().key.clone();
        let mut failure: ApiFailure = serde_json::from_value(json!({
            "code": "revision_conflict", "message": "Membership changed", "current_revision": 5,
            "blockers": [{"kind": "live_instance", "id": "worker"}]
        }))
        .unwrap();
        failure.status = 412;
        command.accept(Reply {
            key,
            result: Err(failure.into()),
        });
        assert!(!command.locked());
        assert_eq!(command.failed_status, Some(412));
        assert!(
            command
                .error
                .as_deref()
                .unwrap()
                .contains("Current revision: 5")
        );
    }
}
