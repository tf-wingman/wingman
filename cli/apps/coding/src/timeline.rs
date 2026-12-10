//! The terminal transcript uses the same reader for saved and live rows.

use crate::{
    App,
    markdown::{self, Accent, Fragments},
    model,
};
use anyhow::Result;
use std::{
    collections::{HashMap, HashSet},
    ops::Range,
};
use tokio::task::JoinHandle;
use wingman_client::coding::{
    transcript::Entry,
    work::{WorkReport, WorkSummary, read_work, state_label},
};
use wingman_terminal::text::inert;

#[derive(Clone, PartialEq, Eq, Hash)]
pub enum Disclosure {
    Work(String),
    Item(String, String, Option<usize>),
    Prepared(u64),
    Conversation(u64),
}

#[derive(Clone, Copy)]
pub enum Tone {
    Body,
    Prompt,
    Detail,
    Heading,
    Added,
    Failed,
}

#[derive(Clone)]
pub struct Row {
    pub offset: usize,
    pub tone: Tone,
    pub disclosure: Option<Disclosure>,
    pub accents: Vec<(Range<usize>, Accent)>,
}

type WorkRead = JoinHandle<(String, Result<Option<WorkReport>>)>;

#[derive(Default)]
pub struct Timeline {
    pub rows: Vec<Row>,
    pub selected: Option<Disclosure>,
    pub width: usize,
    open: HashSet<Disclosure>,
    reports: HashMap<String, Result<Option<WorkReport>>>,
    pub load: Option<WorkRead>,
}

impl Drop for Timeline {
    fn drop(&mut self) {
        if let Some(load) = &self.load {
            load.abort();
        }
    }
}

#[derive(Default)]
struct Builder {
    text: String,
    rows: Vec<Row>,
}

impl Builder {
    fn row(&mut self, text: &str, tone: Tone, disclosure: Option<Disclosure>) {
        self.row_fragments(vec![(None, inert(text))], tone, disclosure);
    }

    fn row_fragments(&mut self, parts: Fragments, tone: Tone, disclosure: Option<Disclosure>) {
        let offset = self.text.len();
        let mut accents = Vec::new();
        for (accent, part) in parts {
            let start = self.text.len();
            self.text.push_str(&part);
            if let Some(accent) = accent {
                accents.push((start..self.text.len(), accent));
            }
        }
        self.rows.push(Row {
            offset,
            tone,
            disclosure,
            accents,
        });
        self.text.push('\n');
    }

    fn reply(&mut self, text: &str, width: usize) {
        for row in markdown::render(text, width) {
            self.row_fragments(row, Tone::Body, None);
        }
    }

    fn disclosure(&mut self, title: &str, key: Disclosure, open: bool, tone: Tone) {
        let glyph = if open { "▾" } else { "▸" };
        self.row(&format!("{glyph} {title}"), tone, Some(key));
    }

    fn entry(&mut self, app: &App, entry: &Entry, detailed: bool) {
        if let Some(work) = &entry.work {
            self.work(&app.timeline, work);
            self.row("", Tone::Body, None);
        }
        if detailed {
            self.row(
                &format!("{} · {}", entry.kind, entry.at),
                Tone::Detail,
                None,
            );
        }
        if entry.prompt() {
            self.row("", Tone::Prompt, None);
            for line in entry.content().split('\n') {
                self.row(line, Tone::Prompt, None);
            }
            self.row("", Tone::Prompt, None);
        } else if entry.reply() {
            self.reply(entry.content(), app.detail_cols);
            self.row("", Tone::Body, None);
            let timestamp = entry.at.split('.').next().unwrap_or(&entry.at);
            self.row(
                &timestamp.trim_end_matches('Z').replace('T', " "),
                Tone::Detail,
                None,
            );
        } else {
            for line in entry.content().lines() {
                self.row(line, Tone::Failed, None);
            }
        }
        if let Some(prepared) = entry.prepared()
            && detailed
        {
            let key = Disclosure::Prepared(entry.sequence);
            let open = app.timeline.open.contains(&key);
            self.disclosure("Prepared input", key, open, Tone::Detail);
            self.row(prepared, Tone::Detail, None);
        }
        let references = model::entry_references(entry, app.meta.as_ref());
        if !references.is_empty() {
            self.row(references.trim_end(), Tone::Detail, None);
        }
        self.row("", Tone::Body, None);
    }

    fn work(&mut self, timeline: &Timeline, summary: &WorkSummary) {
        let id = &summary.request_id;
        let key = Disclosure::Work(id.clone());
        let open = timeline.open.contains(&key);
        let tone = if summary.failed > 0 {
            Tone::Failed
        } else {
            Tone::Detail
        };
        self.disclosure(&summary.label(), key, open, tone);
        if !open {
            return;
        }
        let report = match timeline.reports.get(id) {
            Some(Ok(Some(report))) => report,
            missing => {
                let message = match missing {
                    Some(Err(_)) => "  Work unavailable · collapse and reopen to retry",
                    Some(Ok(None)) => "  Work evidence is unavailable",
                    _ => "  Loading work…",
                };
                self.row(message, Tone::Detail, None);
                return;
            }
        };
        for item in &report.items {
            let tone = if item.state == "failed" {
                Tone::Failed
            } else {
                Tone::Heading
            };
            if item.kind == "command" {
                let key = Disclosure::Item(id.clone(), item.id.clone(), None);
                let open = timeline.open.contains(&key);
                self.disclosure(
                    &format!("{} · {}", item.command_label(), item.command_status()),
                    key,
                    open,
                    tone,
                );
                if open {
                    self.excerpt(
                        item.output
                            .as_deref()
                            .unwrap_or("No output excerpt available."),
                        false,
                    );
                }
                continue;
            }
            for (index, file) in item.files.iter().enumerate() {
                let key = Disclosure::Item(id.clone(), item.id.clone(), Some(index));
                let open = timeline.open.contains(&key);
                self.disclosure(
                    &format!("{} · {}", file.path, item.file_status(file)),
                    key,
                    open,
                    tone,
                );
                if open {
                    self.excerpt(
                        file.diff.as_deref().unwrap_or("No diff excerpt available."),
                        true,
                    );
                }
            }
            if item.files.is_empty() {
                self.row(
                    &format!("  File operation · {}", state_label(&item.state)),
                    tone,
                    None,
                );
            }
            if item.omitted_files > 0 {
                self.row(
                    &format!("  {} paths omitted", item.omitted_files),
                    Tone::Detail,
                    None,
                );
            }
        }
    }

    fn excerpt(&mut self, text: &str, diff: bool) {
        for line in text.lines() {
            let tone = if diff && line.starts_with('+') {
                Tone::Added
            } else if diff && line.starts_with('-') {
                Tone::Failed
            } else {
                Tone::Body
            };
            self.row(&format!("    {line}"), tone, None);
        }
    }
}

impl App {
    pub fn refresh_timeline(&mut self) {
        let mut output = Builder::default();
        if let Some(page) = &self.transcript {
            if page.items.is_empty() && !self.active_turn() {
                output.row("No messages yet", Tone::Detail, None);
            }
            for group in page.rows() {
                if group[0].activity() {
                    let key = Disclosure::Conversation(group[0].sequence);
                    let open = self.timeline.open.contains(&key);
                    output.disclosure(
                        &format!("Conversation details · {}", group.len()),
                        key,
                        open,
                        Tone::Detail,
                    );
                    if !open {
                        continue;
                    }
                }
                for entry in group {
                    output.entry(self, entry, entry.activity() || self.prepared);
                }
            }
        }
        if self
            .transcript
            .as_ref()
            .is_none_or(|page| page.next_cursor.is_none())
        {
            let work = self.live.work.as_ref().filter(|summary| {
                self.transcript.as_ref().is_none_or(|page| {
                    !page.items.iter().any(|entry| {
                        entry
                            .work
                            .as_ref()
                            .is_some_and(|work| work.request_id == summary.request_id)
                    })
                })
            });
            if let Some(work) = work {
                output.work(&self.timeline, work);
            }
            if self.active_turn() && self.live.connected {
                let activity = work
                    .and_then(|work| work.current.as_deref())
                    .unwrap_or("Working…");
                output.row(activity, Tone::Detail, None);
            }
            if !self.live.text.is_empty() {
                output.reply(&self.live.text, self.detail_cols);
            }
        }
        let anchor = self.reader.anchor();
        let height = self.detail_rows.max(1);
        let follows =
            self.reader.row_count() <= height || self.reader.visible(height + 1).count() <= height;
        let text = output.text.strip_suffix('\n').unwrap_or(&output.text);
        self.reader.set(text, self.detail_cols);
        if follows
            && !self
                .timeline
                .selected
                .as_ref()
                .is_some_and(|key| self.timeline.open.contains(key))
        {
            self.pending_end = true;
        } else {
            self.reader.seek(anchor);
        }
        self.timeline.rows = output.rows;
        self.timeline.width = self.detail_cols;
    }

    pub fn select_disclosure(&mut self, back: bool) {
        let candidates: Vec<_> = self
            .timeline
            .rows
            .iter()
            .filter(|row| row.disclosure.is_some())
            .collect();
        let Some(first) = candidates.first() else {
            return;
        };
        let current = candidates
            .iter()
            .position(|row| row.disclosure == self.timeline.selected);
        let row = match current {
            Some(index) if back => candidates[index.saturating_sub(1)],
            Some(index) => candidates[(index + 1).min(candidates.len() - 1)],
            None => candidates
                .iter()
                .copied()
                .find(|row| row.offset >= self.reader.anchor())
                .unwrap_or(first),
        };
        self.timeline.selected = row.disclosure.clone();
        if !self
            .reader
            .visible_with_offsets(self.detail_rows + 1)
            .any(|(offset, _)| offset == row.offset)
        {
            self.reader.seek(row.offset);
        }
    }

    pub fn toggle_disclosure(&mut self, key: Disclosure) {
        self.timeline.selected = Some(key.clone());
        if !self.timeline.open.remove(&key) {
            self.timeline.open.insert(key.clone());
            if let Disclosure::Work(request) = key {
                self.fetch_work(request);
            }
        }
        self.refresh_timeline();
    }

    pub fn fetch_work(&mut self, request: String) {
        if let Some(load) = self.timeline.load.take() {
            load.abort();
        }
        let Some((client, instance)) = self
            .client
            .clone()
            .zip(self.current().map(|i| i.id.clone()))
        else {
            return;
        };
        self.timeline.load = Some(tokio::spawn(async move {
            let result = read_work(&client, &instance, &request).await;
            (request, result)
        }));
    }

    pub fn update_work(&mut self, request: String, result: Result<Option<WorkReport>>) {
        if self.timeline.reports.len() >= 32 && !self.timeline.reports.contains_key(&request) {
            self.timeline.reports.clear();
        }
        self.timeline.reports.insert(request, result);
        self.refresh_timeline();
    }

    pub fn refresh_open_work(&mut self) {
        if let Some(work) = &self.live.work
            && self
                .timeline
                .open
                .contains(&Disclosure::Work(work.request_id.clone()))
            && self.timeline.load.is_none()
        {
            self.fetch_work(work.request_id.clone());
        }
    }
}
