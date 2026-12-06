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
    #[serde(rename = "type", default)]
    pub kind: String,
    pub unit: Option<String>,
    pub choices: Option<Vec<String>>,
    #[serde(rename = "default", default)]
    pub default_value: Value,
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

impl Setting {
    pub fn desired(&self) -> &Value {
        if self.pending.is_null() {
            &self.effective
        } else {
            &self.pending
        }
    }

    pub fn parse(&self, text: &str) -> Result<Value> {
        if !self.mutable || self.kind == "secret" {
            bail!("This setting is read-only");
        }
        let value = match self.kind.as_str() {
            "integer" => serde_json::from_str::<Value>(text.trim())
                .ok()
                .filter(|value| value.as_i64().is_some() || value.as_u64().is_some())
                .ok_or_else(|| anyhow::anyhow!("Enter a whole number"))?,
            "number" => serde_json::from_str::<Value>(text.trim())
                .ok()
                .filter(Value::is_number)
                .ok_or_else(|| anyhow::anyhow!("Enter a finite number"))?,
            "boolean" => match text.trim() {
                "true" => Value::Bool(true),
                "false" => Value::Bool(false),
                _ => bail!("Choose true or false"),
            },
            "object" => serde_json::from_str::<Value>(text)
                .ok()
                .filter(Value::is_object)
                .ok_or_else(|| anyhow::anyhow!("Enter a JSON object"))?,
            "string" => Value::String(text.into()),
            _ => bail!("Unsupported setting type; this value remains read-only"),
        };
        if let Some(number) = value.as_f64()
            && (self.min.is_some_and(|min| number < min)
                || self.max.is_some_and(|max| number > max))
        {
            bail!("The value is outside the service's permitted range");
        }
        if let Some(choices) = &self.choices
            && !choices
                .iter()
                .any(|choice| Some(choice.as_str()) == value.as_str())
        {
            bail!("Choose one of the service's allowed values");
        }
        Ok(value)
    }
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
    #[serde(deserialize_with = "drill_query")]
    pub query: BTreeMap<String, String>,
}

fn drill_query<'de, D: serde::Deserializer<'de>>(
    deserializer: D,
) -> std::result::Result<BTreeMap<String, String>, D::Error> {
    let query = BTreeMap::<String, Option<String>>::deserialize(deserializer)?;
    Ok(query
        .into_iter()
        .filter_map(|(key, value)| value.map(|value| (key, value)))
        .collect())
}

#[derive(Clone, Debug, Deserialize)]
pub struct Metric {
    pub code: String,
    pub value: Option<f64>,
    pub unit: String,
    pub state: String,
    pub reporting_count: Option<u64>,
    pub eligible_count: Option<u64>,
    pub observed_at: Option<String>,
    pub window_start: Option<String>,
    pub window_end: Option<String>,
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
    fn null_drilldown_filters_are_absent_and_literal_values_stay_intact() {
        let drill: DrillDown = serde_json::from_value(json!({
            "route": "/board", "query": {
                "project_id": null, "snapshot": "one snapshot", "node_id": "host&status=done"
            }
        }))
        .unwrap();
        assert!(!drill.query.contains_key("project_id"));
        assert_eq!(drill.query["snapshot"], "one snapshot");
        assert_eq!(drill.query["node_id"], "host&status=done");
    }

    fn setting(kind: &str) -> Setting {
        serde_json::from_value(json!({"key": "setting", "label": "Setting", "type": kind,
            "effective": 5, "mutable": true, "restart_required": false, "min": 1, "max": 300}))
        .unwrap()
    }

    #[test]
    fn declared_types_are_validated_without_coercing_invalid_values() {
        assert_eq!(setting("integer").parse("13").unwrap(), json!(13));
        for value in ["1.5", "1e2", "0", "301", "true", "null"] {
            assert!(setting("integer").parse(value).is_err());
        }
        assert!(setting("number").parse("NaN").is_err());
        assert_eq!(setting("number").parse("1.5").unwrap(), json!(1.5));
        assert_eq!(setting("boolean").parse("false").unwrap(), json!(false));
        assert!(setting("boolean").parse("yes").is_err());
        assert_eq!(
            setting("object")
                .parse("{\"discord\": \"commander\"}")
                .unwrap(),
            json!({"discord": "commander"})
        );
        assert!(setting("object").parse("[]").is_err());
        assert!(setting("secret").parse("never-write").is_err());
    }

    #[test]
    fn pending_values_and_service_choices_remain_explicit() {
        let mut definition = setting("string");
        definition.choices = Some(vec!["one".into(), "two".into()]);
        definition.pending = json!("two");
        assert_eq!(definition.desired(), &json!("two"));
        assert_eq!(definition.parse("one").unwrap(), json!("one"));
        assert!(definition.parse("three").is_err());
    }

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
