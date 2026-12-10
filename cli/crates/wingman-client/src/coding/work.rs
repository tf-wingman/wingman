//! Display evidence and its compact turn summary from Hangar.

use crate::api::ServiceClient;
use anyhow::{Result, ensure};
use serde::Deserialize;

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct WorkSummary {
    pub request_id: String,
    pub files_changed: usize,
    pub file_operations: usize,
    pub commands: usize,
    pub failed: usize,
    pub omitted: usize,
    pub current: Option<String>,
    #[serde(default)]
    pub paths: Vec<String>,
}

impl WorkSummary {
    pub fn label(&self) -> String {
        let mut parts = Vec::new();
        if self.files_changed > 0 {
            let noun = if self.files_changed == 1 {
                "file"
            } else {
                "files"
            };
            parts.push(format!("{} {noun} changed", self.files_changed));
        } else if self.file_operations > 0 {
            parts.push(count(self.file_operations, "file operation"));
        }
        if self.commands > 0 {
            parts.push(count(self.commands, "command"));
        }
        if self.failed > 0 {
            parts.push(count(self.failed, "failed operation"));
        }
        if self.omitted > 0 {
            parts.push(format!("{} omitted", self.omitted));
        }
        parts.join(" · ")
    }
}

fn count(value: usize, noun: &str) -> String {
    let plural = if value == 1 { "" } else { "s" };
    format!("{value} {noun}{plural}")
}

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct WorkReport {
    pub request_id: String,
    pub items: Vec<WorkItem>,
}

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct WorkItem {
    pub id: String,
    pub kind: String,
    pub state: String,
    pub files: Vec<WorkFile>,
    pub omitted_files: usize,
    pub command: Option<String>,
    pub exit_code: Option<i32>,
    pub output: Option<String>,
}

impl WorkItem {
    pub fn command_label(&self) -> &str {
        self.command.as_deref().unwrap_or("Command")
    }

    pub fn command_status(&self) -> String {
        match self.exit_code {
            Some(code) => format!("Exit {code}"),
            None => state_label(&self.state).to_owned(),
        }
    }

    pub fn file_status(&self, file: &WorkFile) -> &'static str {
        if self.state != "completed" {
            return state_label(&self.state);
        }
        match file.change.as_deref() {
            Some("created") => "Created",
            Some("modified") => "Modified",
            Some("deleted") => "Deleted",
            _ => "Changed",
        }
    }
}

pub fn state_label(value: &str) -> &'static str {
    match value {
        "pending" => "Pending",
        "running" => "Running",
        "completed" => "Completed",
        "failed" => "Failed",
        "declined" => "Declined",
        "interrupted" => "Interrupted",
        _ => "Outcome unknown",
    }
}

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct WorkFile {
    pub path: String,
    pub change: Option<String>,
    pub diff: Option<String>,
}

pub async fn read_work(
    client: &ServiceClient,
    instance: &str,
    request: &str,
) -> Result<Option<WorkReport>> {
    let report: Option<WorkReport> = client
        .get(&format!("instances/{instance}/turns/{request}/work"))
        .await?;
    ensure!(
        report
            .as_ref()
            .is_none_or(|report| report.request_id == request),
        "Hangar returned work for a different turn"
    );
    Ok(report)
}
