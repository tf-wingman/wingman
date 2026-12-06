//! SSH approval and membership changes target a captured host and cluster revision.

use crate::command::Request;
use crate::model::{Instance, Node, NodePage};
use anyhow::{Result, bail};
use reqwest::Method;
use serde::{Deserialize, Serialize};
use serde_json::json;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{Page, ServiceClient},
    reader::Reader,
};

#[derive(Clone, Debug, Serialize)]
pub struct Target {
    pub user: String,
    pub host: String,
    pub port: u16,
    pub identity_ref: String,
    pub https_base: String,
}

impl Target {
    pub fn fields(&self) -> Vec<(String, String)> {
        vec![
            ("SSH username".into(), self.user.clone()),
            ("SSH hostname".into(), self.host.clone()),
            ("SSH port".into(), self.port.to_string()),
            ("SSH identity reference".into(), self.identity_ref.clone()),
            ("Hangar HTTPS API base".into(), self.https_base.clone()),
        ]
    }

    pub fn from_fields(values: &[String]) -> Result<Self> {
        if values.len() != 5 || values.iter().any(|value| value.trim().is_empty()) {
            bail!("Complete every SSH and HTTPS target field");
        }
        let port: u16 = values[2]
            .parse()
            .map_err(|_| anyhow::anyhow!("SSH port must be 1–65535"))?;
        if port == 0 {
            bail!("SSH port must be 1–65535");
        }
        // Validate a URL without opening a connection to the target. The
        // connected Hangar performs every SSH and HTTPS installation check.
        ServiceClient::new(
            values[4].trim(),
            wingman_terminal::profile::Service::Hangar,
            None,
        )?;
        Ok(Self {
            user: values[0].trim().into(),
            host: values[1].trim().into(),
            port,
            identity_ref: values[3].trim().into(),
            https_base: values[4].trim().into(),
        })
    }
}

impl Default for Target {
    fn default() -> Self {
        Self {
            user: String::new(),
            host: String::new(),
            port: 22,
            identity_ref: String::new(),
            https_base: String::new(),
        }
    }
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum Probe {
    ConfirmationRequired {
        fingerprint: String,
    },
    Verified {
        fingerprint: String,
        probe_id: String,
        expires_at: String,
        node_identity: InstalledNode,
        cluster_id: String,
        api_major: u32,
        installed: bool,
        https_reachable: bool,
    },
}

#[derive(Clone, Debug, Deserialize)]
pub struct InstalledNode {
    pub id: String,
    pub user: String,
    pub host: String,
    pub role: String,
}

#[derive(Clone, Copy)]
pub enum Phase {
    Probe,
    Add,
    Remove,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Approve,
    Commit,
    Retry,
    Refresh,
    Edit,
    Next,
    First,
}

pub struct Snapshot {
    pub membership: NodePage,
    pub node: Option<Node>,
    pub instances: Option<Page<Instance>>,
}

pub struct Reply {
    pub serial: u64,
    pub generation: u64,
    pub result: Result<Snapshot>,
}

pub struct Membership {
    pub serial: u64,
    pub target: Option<Target>,
    pub node: Option<Node>,
    pub probe: Option<Probe>,
    pub phase: Phase,
    pub snapshot: Option<Snapshot>,
    pub loading: bool,
    pub error: Option<String>,
    pub reader: Reader,
    cursor: Option<String>,
    generation: u64,
    job: Option<JoinHandle<()>>,
}

impl Membership {
    pub fn new(serial: u64, target: Option<Target>, node: Option<Node>) -> Self {
        Self {
            serial,
            target,
            node,
            probe: None,
            phase: Phase::Probe,
            snapshot: None,
            loading: false,
            error: None,
            reader: Reader::default(),
            cursor: None,
            generation: 0,
            job: None,
        }
    }

    pub fn refresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
        self.generation += 1;
        self.loading = true;
        self.error = None;
        let (serial, generation) = (self.serial, self.generation);
        let node_id = self.node.as_ref().map(|node| node.id.clone());
        let cursor = self.cursor.clone();
        self.job = Some(tokio::spawn(async move {
            let result = async {
                let membership = client.get("nodes?limit=1").await?;
                let (node, instances) = if let Some(id) = node_id {
                    let node_path = format!("nodes/{id}");
                    let instances_path = {
                        let mut query = url::form_urlencoded::Serializer::new(String::new());
                        query.append_pair("node_id", &id).append_pair("limit", "50");
                        if let Some(cursor) = cursor {
                            query.append_pair("cursor", &cursor);
                        }
                        format!("instances?{}", query.finish())
                    };
                    let (node, instances) =
                        tokio::try_join!(client.get(&node_path), client.get(&instances_path))?;
                    (Some(node), Some(instances))
                } else {
                    (None, None)
                };
                Ok(Snapshot {
                    membership,
                    node,
                    instances,
                })
            }
            .await;
            let _ = sender
                .send(Reply {
                    serial,
                    generation,
                    result,
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> bool {
        if reply.serial != self.serial || reply.generation != self.generation {
            return false;
        }
        self.loading = false;
        match reply.result {
            Ok(snapshot) => {
                if let Some(node) = &snapshot.node {
                    self.node = Some(node.clone());
                }
                self.snapshot = Some(snapshot);
                self.error = None;
            }
            Err(error) => self.error = Some(format!("{error:#}")),
        }
        true
    }

    pub fn has_previous(&self) -> bool {
        self.cursor.is_some()
    }

    pub fn page(&mut self, first: bool) -> bool {
        if self.loading {
            return false;
        }
        let cursor = if first {
            None
        } else {
            let next = self
                .snapshot
                .as_ref()
                .and_then(|snapshot| snapshot.instances.as_ref())
                .and_then(|instances| instances.next_cursor.clone());
            if next.is_none() {
                return false;
            }
            next
        };
        self.cursor = cursor;
        true
    }

    pub fn probe_request(&mut self, client: ServiceClient, approved: bool) -> Result<Request> {
        let target = self
            .target
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("No SSH target"))?;
        let mut body = serde_json::to_value(target)?;
        body["actor"] = json!({"kind": "commander"});
        if approved {
            let Some(Probe::ConfirmationRequired { fingerprint }) = &self.probe else {
                bail!("No fingerprint awaits approval");
            };
            body["approved_fingerprint"] = json!(fingerprint);
        }
        self.phase = Phase::Probe;
        Ok(Request::new(
            client,
            Method::POST,
            "node-probes".into(),
            body,
            None,
        ))
    }

    pub fn commit_request(&mut self, client: ServiceClient) -> Result<Request> {
        if self.loading || self.error.is_some() {
            bail!("Refresh membership before confirming");
        }
        let snapshot = self
            .snapshot
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("Membership has not loaded"))?;
        let etag = Some(snapshot.membership.membership_etag.clone());
        if let Some(node) = &self.node {
            if node.role == "main"
                || node.retired_at.is_some()
                || !node.blockers.is_empty()
                || snapshot.instances.is_none()
            {
                bail!("This node is not eligible for removal");
            }
            self.phase = Phase::Remove;
            Ok(Request::new(
                client,
                Method::DELETE,
                format!("nodes/{}", node.id),
                json!({"actor": {"kind": "commander"}}),
                etag,
            ))
        } else {
            let Some(Probe::Verified {
                probe_id,
                installed: true,
                https_reachable: true,
                api_major: 1,
                node_identity,
                ..
            }) = &self.probe
            else {
                bail!("Verify the SSH fingerprint and installed Hangar identity first");
            };
            if node_identity.role != "secondary" {
                bail!("Only a Secondary may be added");
            }
            self.phase = Phase::Add;
            Ok(Request::new(
                client,
                Method::POST,
                "nodes".into(),
                json!({"actor": {"kind": "commander"}, "probe_id": probe_id}),
                etag,
            ))
        }
    }
}

impl Drop for Membership {
    fn drop(&mut self) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
    }
}
