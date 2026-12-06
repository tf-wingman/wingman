//! Service-owned configuration and aggregate data, independent of a client view.

use crate::api::{ServiceClient, Versioned};
use anyhow::{Result, bail};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Clone, Debug, Deserialize)]
pub struct Setting {
    pub key: String,
    pub label: String,
    #[serde(default)]
    pub effective: Value,
    #[serde(default)]
    pub pending: Value,
    pub mutable: bool,
    pub restart_required: bool,
    pub min: Option<f64>,
    pub max: Option<f64>,
    pub configured: Option<bool>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Config {
    pub target: Value,
    pub revision: u64,
    pub settings: Vec<Setting>,
    pub observed_at: String,
    pub drift: Value,
}

#[derive(Clone, Debug, Deserialize)]
pub struct DrillDown {
    pub route: String,
    pub query: BTreeMap<String, String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Metric {
    pub code: String,
    pub value: Option<f64>,
    pub unit: String,
    pub state: String,
    pub drill_down: Option<DrillDown>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Day {
    pub date: String,
    pub metrics: Vec<Metric>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Commander {
    pub as_of: String,
    pub metrics: Vec<Metric>,
    pub daily: Vec<Day>,
}

#[derive(Clone)]
pub struct PendingCommand {
    pub client: ServiceClient,
    pub path: String,
    pub key: String,
    pub etag: String,
    pub body: Value,
}

impl PendingCommand {
    pub fn config(
        client: ServiceClient,
        path: &str,
        config: &Versioned<Config>,
        changes: Value,
    ) -> Result<Self> {
        let etag = config.etag.clone().ok_or_else(|| {
            anyhow::anyhow!("The configuration has no revision tag. Refresh before applying.")
        })?;
        // The process-local counter makes keys distinct even on coarse clocks.
        static COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let key = format!(
            "terminal-{}-{}-{}",
            std::process::id(),
            SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos(),
            COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
        );
        Ok(Self {
            client,
            path: path.into(),
            key,
            etag,
            body: json!({ "actor": { "kind": "commander" }, "target": config.data.target, "changes": changes }),
        })
    }

    pub async fn apply(&self) -> Result<Value> {
        self.client
            .command(
                reqwest::Method::PATCH,
                &self.path,
                &self.body,
                &self.key,
                Some(&self.etag),
            )
            .await
    }
}

pub fn integer_change(config: &Config, key: &str, text: &str) -> Result<Value> {
    let setting = config
        .settings
        .iter()
        .find(|setting| setting.key == key && setting.mutable)
        .ok_or_else(|| anyhow::anyhow!("This setting is read-only"))?;
    let value: u64 = text
        .parse()
        .map_err(|_| anyhow::anyhow!("Enter a whole nonnegative number"))?;
    if setting.min.is_some_and(|min| (value as f64) < min)
        || setting.max.is_some_and(|max| (value as f64) > max)
    {
        bail!("The value is outside the service's permitted range");
    }
    Ok(json!({ key: value }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacted_settings_do_not_require_a_secret_value() {
        let setting: Setting = serde_json::from_value(json!({
            "key": "credential", "label": "Credential", "mutable": false,
            "restart_required": true, "configured": true
        }))
        .unwrap();
        assert!(setting.effective.is_null());
        assert!(setting.pending.is_null());
        assert_eq!(setting.configured, Some(true));
    }
}
