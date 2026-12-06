//! Observed reports and Commander summaries retain their snapshot across drill-downs.

use crate::model::{Report, drill_filters};
use anyhow::{Result, bail};
use std::collections::BTreeMap;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{ApiFailure, ServiceClient},
    operator::{Commander, DrillDown},
};

pub const FILTERS: [(&str, &str); 6] = [
    ("project_id", "Project ID (empty: all projects)"),
    ("participant_id", "Participant agent ID"),
    ("role", "Role (creator/assignee/tester/fixer)"),
    ("node_id", "Assignment node ID"),
    ("from_date", "From (UTC date, inclusive)"),
    ("until_date", "Until (UTC date, exclusive)"),
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Kind {
    Reports,
    Commander,
}
impl Kind {
    pub fn resource(self) -> &'static str {
        match self {
            Self::Reports => "reports",
            Self::Commander => "commander",
        }
    }
}
pub enum Data {
    Report(Box<Report>),
    Commander(Box<Commander>),
}
pub struct Reply {
    pub generation: u64,
    pub origin: String,
    pub path: String,
    pub result: Result<Data>,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Destination {
    Board(BTreeMap<String, String>),
    Projects,
    Reports(BTreeMap<String, String>),
}
pub struct Row {
    pub key: String,
    pub label: String,
    pub value: Option<f64>,
    pub unit: String,
    pub state: String,
    pub destination: Option<Destination>,
}
impl Row {
    fn metric(key: String, label: String, metric: &wingman_terminal::operator::Metric) -> Self {
        Self {
            key,
            label,
            value: metric.value,
            unit: metric.unit.clone(),
            state: metric.state.clone(),
            destination: metric.drill_down.as_ref().and_then(destination),
        }
    }
}
pub struct State {
    pub kind: Kind,
    pub report: Option<Report>,
    pub commander: Option<Commander>,
    pub filters: BTreeMap<String, String>,
    pub selected: Option<String>,
    pub version: u64,
    pub loading: bool,
    pub error: Option<String>,
    pub expired: bool,
    generation: u64,
    origin: String,
    pending: Option<String>,
    job: Option<JoinHandle<()>>,
}
impl Default for State {
    fn default() -> Self {
        Self {
            kind: Kind::Reports,
            report: None,
            commander: None,
            filters: BTreeMap::new(),
            selected: None,
            version: 0,
            loading: false,
            error: None,
            expired: false,
            generation: 0,
            origin: String::new(),
            pending: None,
            job: None,
        }
    }
}
impl State {
    pub fn cancel(&mut self) {
        self.generation = self.generation.wrapping_add(1);
        if let Some(job) = self.job.take() {
            job.abort();
        }
        self.pending = None;
        self.loading = false;
    }
    pub fn reset(&mut self) {
        self.cancel();
        self.report = None;
        self.commander = None;
        self.filters.clear();
        self.origin.clear();
        self.selected = None;
        self.version = self.version.wrapping_add(1);
        self.error = None;
        self.expired = false;
    }
    pub fn set_filters(&mut self, filters: BTreeMap<String, String>) -> Result<()> {
        validate_filters(&filters)?;
        self.cancel();
        self.filters = filters;
        self.report = None;
        self.selected = None;
        self.error = None;
        self.version = self.version.wrapping_add(1);
        Ok(())
    }
    pub fn load(
        &mut self,
        kind: Kind,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
        fresh: bool,
    ) {
        self.cancel();
        if self.origin != client.base.as_str() {
            let initial = self.origin.is_empty().then(|| self.filters.clone());
            self.reset();
            if let Some(filters) = initial {
                self.filters = filters;
            }
            self.origin = client.base.to_string();
        }
        if self.kind != kind {
            self.kind = kind;
            self.selected = None;
            self.version = self.version.wrapping_add(1);
        }
        if fresh && kind == Kind::Reports {
            self.filters.remove("snapshot");
        }
        let filters = if kind == Kind::Reports {
            self.filters.clone()
        } else {
            BTreeMap::new()
        };
        let mut query = url::form_urlencoded::Serializer::new(String::new());
        for (key, value) in &filters {
            query.append_pair(key, value);
        }
        let query = query.finish();
        let path = if query.is_empty() {
            kind.resource().into()
        } else {
            format!("{}?{query}", kind.resource())
        };
        let generation = self.generation;
        let origin = self.origin.clone();
        self.pending = Some(path.clone());
        self.loading = true;
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            let result = match kind {
                Kind::Reports => client
                    .get::<Report>(&path)
                    .await
                    .map(|data| Data::Report(Box::new(data))),
                Kind::Commander => client
                    .get::<Commander>(&path)
                    .await
                    .map(|data| Data::Commander(Box::new(data))),
            };
            let _ = sender
                .send(Reply {
                    generation,
                    origin,
                    path,
                    result,
                })
                .await;
        }));
    }
    pub fn accept(&mut self, reply: Reply) -> bool {
        if reply.generation != self.generation
            || reply.origin != self.origin
            || self.pending.as_ref() != Some(&reply.path)
        {
            return false;
        }
        self.pending = None;
        self.job = None;
        self.loading = false;
        let result = reply.result.and_then(|data| self.install(data));
        match result {
            Ok(()) => {
                self.error = None;
                self.expired = false;
            }
            Err(error) => {
                self.expired = error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|error| error.status == 410);
                self.error = Some(format!("{error:#}"));
            }
        }
        true
    }
    fn install(&mut self, data: Data) -> Result<()> {
        match (self.kind, data) {
            (Kind::Reports, Data::Report(report)) => {
                if self
                    .filters
                    .get("snapshot")
                    .is_some_and(|id| *id != report.snapshot)
                {
                    bail!("The report does not match the requested snapshot");
                }
                if !valid_date(&report.from_date)
                    || !valid_date(&report.until_date)
                    || report.from_date >= report.until_date
                {
                    bail!("The report returned an invalid UTC date window");
                }
                self.report = Some(*report);
            }
            (Kind::Commander, Data::Commander(commander)) => self.commander = Some(*commander),
            _ => bail!("The service returned a different analytics view"),
        }
        self.version = self.version.wrapping_add(1);
        let rows = self.rows();
        if !rows
            .iter()
            .any(|row| Some(&row.key) == self.selected.as_ref())
        {
            self.selected = rows.first().map(|row| row.key.clone());
        }
        Ok(())
    }
    pub fn move_selection(&mut self, delta: isize) {
        let rows = self.rows();
        let index = rows
            .iter()
            .position(|row| Some(&row.key) == self.selected.as_ref())
            .unwrap_or(0);
        let next = index
            .saturating_add_signed(delta)
            .min(rows.len().saturating_sub(1));
        self.selected = rows.get(next).map(|row| row.key.clone());
    }
    pub fn rows(&self) -> Vec<Row> {
        match self.kind {
            Kind::Reports => self
                .report
                .as_ref()
                .map(|report| {
                    report
                        .daily
                        .iter()
                        .map(|day| Row {
                            key: format!("day:{}", day.date),
                            label: format!("{} Done", day.date),
                            value: Some(day.done_count as f64),
                            unit: "tasks".into(),
                            state: "measured".into(),
                            destination: Some(Destination::Board(drill_filters(&day.drill_down))),
                        })
                        .chain(report.status_counts.iter().map(|row| Row {
                            key: format!("status:{}", row.status.label()),
                            label: format!("Status · {}", row.status.label()),
                            value: Some(row.count as f64),
                            unit: "tasks".into(),
                            state: "measured".into(),
                            destination: Some(Destination::Board(drill_filters(&row.drill_down))),
                        }))
                        .collect()
                })
                .unwrap_or_default(),
            Kind::Commander => self
                .commander
                .as_ref()
                .map(|view| {
                    view.metrics
                        .iter()
                        .map(|metric| {
                            Row::metric(
                                format!("metric:{}", metric.code),
                                metric_label(&metric.code).into(),
                                metric,
                            )
                        })
                        .chain(view.daily.iter().flat_map(|day| {
                            day.metrics.iter().map(|metric| {
                                Row::metric(
                                    format!("day:{}:{}", day.date, metric.code),
                                    format!("{} {}", day.date, metric_label(&metric.code)),
                                    metric,
                                )
                            })
                        }))
                        .collect()
                })
                .unwrap_or_default(),
        }
    }
}
impl Drop for State {
    fn drop(&mut self) {
        self.cancel();
    }
}

fn destination(drill: &DrillDown) -> Option<Destination> {
    let allowed: &[&str] = match drill.route.as_str() {
        "/board" => &[
            "project_id",
            "participant_id",
            "role",
            "node_id",
            "status",
            "updated_from",
            "updated_until",
            "done_from",
            "done_until",
            "snapshot",
        ],
        "/reports" => &[
            "project_id",
            "participant_id",
            "role",
            "node_id",
            "from_date",
            "until_date",
            "snapshot",
        ],
        "/projects" if drill.query.is_empty() => return Some(Destination::Projects),
        _ => return None,
    };
    if drill
        .query
        .keys()
        .any(|key| !allowed.contains(&key.as_str()))
    {
        return None;
    }
    match drill.route.as_str() {
        "/board" => Some(Destination::Board(drill.query.clone())),
        "/reports" => Some(Destination::Reports(drill.query.clone())),
        _ => None,
    }
}
pub fn metric_label(code: &str) -> &str {
    match code {
        "project_count" => "Current Projects",
        "working_task_count" => "Working Tasks",
        "done_7d" => "Done · 7 days",
        "done_count" => "Done",
        _ => code,
    }
}
pub fn elapsed(seconds: Option<f64>, unit: &str) -> String {
    let Some(seconds) = seconds.filter(|value| value.is_finite() && *value >= 0.0) else {
        return "Unavailable".into();
    };
    if unit != "seconds" {
        return format!("{seconds} {unit}");
    }
    let seconds = seconds.round() as u64;
    let mut parts = vec![];
    if seconds >= 3600 {
        parts.push(format!("{}h", seconds / 3600));
    }
    if seconds % 3600 >= 60 {
        parts.push(format!("{}m", (seconds % 3600) / 60));
    }
    if !seconds.is_multiple_of(60) || parts.is_empty() {
        parts.push(format!("{}s", seconds % 60));
    }
    parts.join(" ")
}
pub fn validate_filters(filters: &BTreeMap<String, String>) -> Result<()> {
    if filters
        .keys()
        .any(|key| key != "snapshot" && !FILTERS.iter().any(|(allowed, _)| key == allowed))
    {
        bail!("Unsupported report filter");
    }
    for key in ["from_date", "until_date"] {
        if filters.get(key).is_some_and(|value| !valid_date(value)) {
            bail!("Use a valid UTC date in YYYY-MM-DD format");
        }
    }
    if let (Some(from), Some(until)) = (filters.get("from_date"), filters.get("until_date"))
        && from >= until
    {
        bail!("Choose an end date after the start date");
    }
    Ok(())
}
fn valid_date(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 10
        || bytes[4] != b'-'
        || bytes[7] != b'-'
        || bytes
            .iter()
            .enumerate()
            .any(|(i, byte)| i != 4 && i != 7 && !byte.is_ascii_digit())
    {
        return false;
    }
    let year: u32 = value[..4].parse().unwrap();
    let month: usize = value[5..7].parse().unwrap();
    let day: u32 = value[8..].parse().unwrap();
    let leap = year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400));
    let days = [
        0,
        31,
        if leap { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ];
    year > 0 && month > 0 && month <= 12 && day > 0 && day <= days[month]
}

#[cfg(test)]
mod tests {
    use super::*;
    use wingman_terminal::profile::Service;
    fn report() -> Report {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../tests/fixtures/web.json")).unwrap();
        serde_json::from_value(fixture["reports"].clone()).unwrap()
    }
    fn client(name: &str) -> ServiceClient {
        ServiceClient::new(name, Service::Formation, None).unwrap()
    }
    fn reply(state: &State, result: Result<Data>) -> Reply {
        Reply {
            generation: state.generation,
            origin: state.origin.clone(),
            path: state.pending.clone().unwrap(),
            result,
        }
    }
    #[tokio::test]
    async fn old_filters_or_endpoints_cannot_replace_the_report_and_failure_keeps_its_selection() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state
            .set_filters(BTreeMap::from([("from_date".into(), "2026-12-01".into())]))
            .unwrap();
        state.load(
            Kind::Reports,
            client("https://one.example/api/v1"),
            sender.clone(),
            false,
        );
        assert_eq!(
            state.pending.as_deref(),
            Some("reports?from_date=2026-12-01")
        );
        let old = reply(&state, Ok(Data::Report(Box::new(report()))));
        state.load(
            Kind::Reports,
            client("https://two.example/api/v1"),
            sender.clone(),
            false,
        );
        assert_eq!(state.pending.as_deref(), Some("reports"));
        assert!(!state.accept(old));
        state.accept(reply(&state, Ok(Data::Report(Box::new(report())))));
        state.move_selection(2);
        let selected = state.selected.clone();
        let timestamp = state.report.as_ref().unwrap().as_of.clone();
        state.load(
            Kind::Reports,
            client("https://two.example/api/v1"),
            sender.clone(),
            true,
        );
        state.accept(reply(&state, Err(anyhow::anyhow!("Offline"))));
        assert_eq!(state.selected, selected);
        assert_eq!(state.report.as_ref().unwrap().as_of, timestamp);
        state.load(
            Kind::Reports,
            client("https://two.example/api/v1"),
            sender.clone(),
            false,
        );
        let old = reply(&state, Ok(Data::Report(Box::new(report()))));
        state
            .set_filters(BTreeMap::from([(
                "project_id".into(),
                "new project".into(),
            )]))
            .unwrap();
        state.load(
            Kind::Reports,
            client("https://two.example/api/v1"),
            sender,
            false,
        );
        assert!(!state.accept(old));
    }
    #[test]
    fn dates_medians_empty_values_and_drilldowns_preserve_the_report_contract() {
        assert_eq!(elapsed(Some(7200.0), "seconds"), "2h");
        assert_eq!(elapsed(None, "seconds"), "Unavailable");
        for date in [
            "2026-02-29",
            "0000-01-01",
            "2026-13-01",
            "2026-12-00",
            "2026-1-01",
        ] {
            assert!(!valid_date(date));
        }
        assert!(valid_date("2028-02-29"));
        assert!(
            validate_filters(&BTreeMap::from([
                ("from_date".into(), "2026-12-07".into()),
                ("until_date".into(), "2026-12-07".into())
            ]))
            .is_err()
        );
        let report = report();
        let snapshot = report.snapshot.clone();
        let mut state = State::default();
        state.install(Data::Report(Box::new(report))).unwrap();
        let rows = state.rows();
        let day = rows.iter().find(|row| row.key == "day:2026-12-02").unwrap();
        let Some(Destination::Board(filters)) = &day.destination else {
            panic!("missing daily drill-down");
        };
        assert_eq!(filters["snapshot"], snapshot);
        assert!(!filters.contains_key("status"));
        assert_eq!(filters["done_from"], "2026-12-02T00:00:00.000Z");
        assert!(
            destination(&DrillDown {
                route: "https://foreign.example/board".into(),
                query: BTreeMap::new()
            })
            .is_none()
        );
    }
}
