//! Revision-pinned history and bounded reference lookup leave the current reader alone.

use crate::model::{HistoryEntry, Task, query_path};
use anyhow::{Result, bail};
use std::collections::{BTreeMap, BTreeSet};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{ApiFailure, Page, ServiceClient},
    cache::PageCache,
    reader::Reader,
};

#[derive(Clone)]
pub struct Tag {
    id: String,
    origin: String,
    sequence: u64,
    epoch: u64,
}
#[derive(Clone)]
enum Selection {
    First,
    Last,
    Keep,
}
#[derive(Clone)]
pub struct WindowRead {
    path: String,
    cursor: Option<String>,
    history: Vec<Option<String>>,
    selection: Selection,
}
#[derive(Clone)]
pub enum Reference {
    Entry(String),
    Evaluation(String),
}
pub enum ResultKind {
    Window(WindowRead, Result<Page<HistoryEntry>>),
    Reference(Result<HistoryEntry>),
    Head(Result<u64>),
}
pub struct Reply {
    pub tag: Tag,
    pub generation: u64,
    pub result: ResultKind,
}
pub struct ReferenceView {
    pub entry: HistoryEntry,
    pub reader: Reader,
}
pub struct State {
    pub id: Option<String>,
    pub sequence: u64,
    pub highest: u64,
    pub window: Option<Page<HistoryEntry>>,
    pub selected: usize,
    pub history_mode: bool,
    pub reader: Reader,
    pub references: Vec<ReferenceView>,
    pub loading: bool,
    pub finding: bool,
    pub error: Option<String>,
    pub reference_error: Option<String>,
    pub head_error: Option<String>,
    pub expired: bool,
    origin: String,
    epoch: u64,
    window_generation: u64,
    reference_generation: u64,
    cursor: Option<String>,
    history: Vec<Option<String>>,
    pages: PageCache<Page<HistoryEntry>>,
    window_job: Option<JoinHandle<()>>,
    reference_job: Option<JoinHandle<()>>,
    head_job: Option<JoinHandle<()>>,
}
impl Default for State {
    fn default() -> Self {
        Self {
            id: None,
            sequence: 0,
            highest: 0,
            window: None,
            selected: 0,
            history_mode: false,
            reader: Default::default(),
            references: vec![],
            loading: false,
            finding: false,
            error: None,
            reference_error: None,
            head_error: None,
            expired: false,
            origin: String::new(),
            epoch: 0,
            window_generation: 0,
            reference_generation: 0,
            cursor: None,
            history: vec![],
            pages: PageCache::new(4),
            window_job: None,
            reference_job: None,
            head_job: None,
        }
    }
}
impl State {
    pub fn cancel(&mut self) {
        self.epoch = self.epoch.wrapping_add(1);
        for job in [
            &mut self.window_job,
            &mut self.reference_job,
            &mut self.head_job,
        ] {
            if let Some(job) = job.take() {
                job.abort();
            }
        }
        self.loading = false;
        self.finding = false;
    }
    pub fn reset(&mut self) {
        self.cancel();
        self.id = None;
        self.sequence = 0;
        self.highest = 0;
        self.window = None;
        self.references.clear();
        self.pages.clear();
        self.selected = 0;
        self.cursor = None;
        self.history.clear();
        self.reader = Default::default();
        self.history_mode = false;
        self.error = None;
        self.reference_error = None;
        self.head_error = None;
        self.expired = false;
    }
    fn tag(&self) -> Tag {
        Tag {
            id: self.id.clone().unwrap(),
            origin: self.origin.clone(),
            sequence: self.sequence,
            epoch: self.epoch,
        }
    }
    pub fn bind(&mut self, task: &Task, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        let different = self.id.as_deref() != Some(&task.id) || self.origin != client.base.as_str();
        if different {
            self.reset();
            self.id = Some(task.id.clone());
            self.origin = client.base.to_string();
        }
        if different || self.sequence != task.sequence || self.window.is_none() {
            self.cancel();
            self.sequence = task.sequence;
            self.highest = self.highest.max(task.sequence);
            self.window = None;
            self.cursor = None;
            self.history.clear();
            self.pages.clear();
            self.references.clear();
            self.selected = 0;
            self.reader = Default::default();
            self.reference_error = None;
            self.load(None, vec![], Selection::First, client, sender, false);
        }
    }
    pub fn current(&self) -> Option<&HistoryEntry> {
        self.window.as_ref()?.items.get(self.selected)
    }
    pub fn displayed_entry(&self) -> Option<&HistoryEntry> {
        self.references
            .last()
            .map(|value| &value.entry)
            .or_else(|| self.current())
    }
    pub fn incoming(&self) -> u64 {
        self.highest.saturating_sub(self.sequence)
    }
    pub fn select(&mut self, index: usize) {
        let count = self.window.as_ref().map_or(0, |page| page.items.len());
        let index = index.min(count.saturating_sub(1));
        if index != self.selected {
            self.selected = index;
            self.reader = Default::default();
        }
        self.references.clear();
        self.cancel_reference();
    }
    pub fn move_entry(&mut self, delta: isize) {
        self.select(self.selected.saturating_add_signed(delta));
    }
    pub fn can_previous(&self) -> bool {
        self.cursor.is_some()
    }
    pub fn previous_label(&self) -> &'static str {
        if self.history.len() > 1 {
            "Older page"
        } else {
            "First page"
        }
    }
    pub fn next(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if let Some(cursor) = self
            .window
            .as_ref()
            .and_then(|page| page.next_cursor.clone())
        {
            let mut history = self.history.clone();
            history.push(self.cursor.clone());
            if history.len() > 64 {
                history.remove(0);
            }
            self.load(
                Some(cursor),
                history,
                Selection::First,
                client,
                sender,
                true,
            );
        }
    }
    pub fn previous(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if self.cursor.is_some() {
            let mut history = self.history.clone();
            let cursor = history.pop().flatten();
            self.load(cursor, history, Selection::Last, client, sender, true);
        }
    }
    pub fn first(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        self.load(None, vec![], Selection::First, client, sender, false);
    }
    pub fn refresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.expired {
            self.first(client, sender);
        } else {
            self.load(
                self.cursor.clone(),
                self.history.clone(),
                Selection::Keep,
                client,
                sender,
                false,
            );
        }
    }
    fn load(
        &mut self,
        cursor: Option<String>,
        history: Vec<Option<String>>,
        selection: Selection,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
        cached: bool,
    ) {
        let Some(id) = &self.id else {
            return;
        };
        if self.origin != client.base.as_str() {
            return;
        }
        if let Some(job) = self.window_job.take() {
            job.abort();
        }
        self.window_generation = self.window_generation.wrapping_add(1);
        let filters = BTreeMap::from([("sequence".into(), self.sequence.to_string())]);
        let path = query_path(
            &format!("tasks/{id}/history"),
            &filters,
            None,
            cursor.as_deref(),
            50,
        );
        let read = WindowRead {
            path: path.clone(),
            cursor,
            history,
            selection,
        };
        self.error = None;
        if cached && let Some(page) = self.pages.get(&path).cloned() {
            if let Err(error) = self.show(read, page) {
                self.error = Some(format!("{error:#}"));
            }
            return;
        }
        let tag = self.tag();
        let generation = self.window_generation;
        self.loading = true;
        self.window_job = Some(tokio::spawn(async move {
            let result = client.get(&path).await;
            let _ = sender
                .send(Reply {
                    tag,
                    generation,
                    result: ResultKind::Window(read, result),
                })
                .await;
        }));
    }
    fn show(&mut self, read: WindowRead, page: Page<HistoryEntry>) -> Result<()> {
        if page.items.len() > 50
            || page
                .items
                .iter()
                .any(|entry| entry.sequence == 0 || entry.sequence > self.sequence)
            || page
                .items
                .windows(2)
                .any(|pair| pair[0].sequence >= pair[1].sequence)
            || page
                .items
                .iter()
                .map(|entry| &entry.id)
                .collect::<BTreeSet<_>>()
                .len()
                != page.items.len()
        {
            bail!("History entries do not match this Task revision");
        }
        if read.cursor.is_some()
            && let Some(previous) = &self.window
            && (previous.snapshot != page.snapshot || previous.as_of != page.as_of)
        {
            bail!("History page belongs to a different snapshot");
        }
        let previous = self.current().map(|entry| entry.id.clone());
        self.selected = match read.selection {
            Selection::First => 0,
            Selection::Last => page.items.len().saturating_sub(1),
            Selection::Keep => previous
                .as_ref()
                .and_then(|id| page.items.iter().position(|entry| &entry.id == id))
                .unwrap_or(0),
        };
        let same_entry = previous.as_ref() == page.items.get(self.selected).map(|entry| &entry.id);
        self.cursor = read.cursor;
        self.history = read.history;
        self.pages.insert(read.path, page.clone());
        self.window = Some(page);
        self.references.clear();
        self.cancel_reference();
        if !same_entry {
            self.reader = Default::default();
        }
        self.loading = false;
        self.error = None;
        self.expired = false;
        Ok(())
    }
    pub fn cancel_reference(&mut self) {
        self.reference_generation = self.reference_generation.wrapping_add(1);
        if let Some(job) = self.reference_job.take() {
            job.abort();
        }
        self.finding = false;
        self.reference_error = None;
    }
    pub fn reference(
        &mut self,
        reference: Reference,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
    ) {
        if self.origin != client.base.as_str() {
            return;
        }
        self.cancel_reference();
        let Some(id) = self.id.clone() else {
            return;
        };
        let known = self
            .window
            .as_ref()
            .and_then(|window| {
                window
                    .items
                    .iter()
                    .find(|entry| matches_reference(entry, &reference))
            })
            .cloned();
        if let Some(entry) = known {
            self.push_reference(entry);
            return;
        }
        let tag = self.tag();
        let generation = self.reference_generation;
        let sequence = self.sequence;
        self.finding = true;
        self.reference_job = Some(tokio::spawn(async move {
            let result = find_reference(&client, &id, sequence, &reference).await;
            let _ = sender
                .send(Reply {
                    tag,
                    generation,
                    result: ResultKind::Reference(result),
                })
                .await;
        }));
    }
    fn push_reference(&mut self, entry: HistoryEntry) {
        if self.references.len() == 16 {
            self.references.remove(0);
        }
        self.references.push(ReferenceView {
            entry,
            reader: Default::default(),
        });
        self.finding = false;
        self.reference_error = None;
    }
    pub fn poll(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.origin != client.base.as_str() {
            return;
        }
        let Some(id) = self.id.clone() else {
            return;
        };
        if self.head_job.as_ref().is_some_and(|job| !job.is_finished()) {
            return;
        }
        let tag = self.tag();
        self.head_job = Some(tokio::spawn(async move {
            let result = client
                .get::<Task>(&format!("tasks/{id}"))
                .await
                .and_then(|task| {
                    if task.id == id {
                        Ok(task.sequence)
                    } else {
                        bail!("Latest Task response has a different identity")
                    }
                });
            let _ = sender
                .send(Reply {
                    tag,
                    generation: 0,
                    result: ResultKind::Head(result),
                })
                .await;
        }));
    }
    pub fn accept(&mut self, reply: Reply) -> bool {
        if self.id.as_ref() != Some(&reply.tag.id)
            || self.origin != reply.tag.origin
            || self.sequence != reply.tag.sequence
            || self.epoch != reply.tag.epoch
        {
            return false;
        }
        match reply.result {
            ResultKind::Window(read, result) if reply.generation == self.window_generation => {
                self.window_job = None;
                self.loading = false;
                let result = result.and_then(|page| self.show(read, page));
                if let Err(error) = result {
                    self.expired = error
                        .downcast_ref::<ApiFailure>()
                        .is_some_and(|error| error.status == 410);
                    self.error = Some(format!("{error:#}"));
                }
                true
            }
            ResultKind::Reference(result) if reply.generation == self.reference_generation => {
                self.reference_job = None;
                self.finding = false;
                match result {
                    Ok(entry) => self.push_reference(entry),
                    Err(error) => self.reference_error = Some(format!("{error:#}")),
                }
                true
            }
            ResultKind::Head(result) => {
                self.head_job = None;
                let old = self.highest;
                let previous = self.head_error.clone();
                match result {
                    Ok(sequence) => {
                        self.highest = self.highest.max(sequence);
                        self.head_error = None;
                    }
                    Err(error) => self.head_error = Some(format!("{error:#}")),
                }
                old != self.highest || previous != self.head_error
            }
            _ => false,
        }
    }
}
impl Drop for State {
    fn drop(&mut self) {
        self.cancel();
    }
}
fn matches_reference(entry: &HistoryEntry, reference: &Reference) -> bool {
    match reference {
        Reference::Entry(id) => entry.id == *id,
        Reference::Evaluation(id) => entry.links.get("evaluated_submission_id") == Some(id),
    }
}
async fn find_reference(
    client: &ServiceClient,
    id: &str,
    sequence: u64,
    reference: &Reference,
) -> Result<HistoryEntry> {
    let mut cursor = None;
    let mut seen = BTreeSet::new();
    let mut last_sequence = 0;
    for _ in 0..sequence {
        let filters = BTreeMap::from([("sequence".into(), sequence.to_string())]);
        let path = query_path(
            &format!("tasks/{id}/history"),
            &filters,
            None,
            cursor.as_deref(),
            100,
        );
        let page: Page<HistoryEntry> = client.get(&path).await?;
        if page.items.len() > 100 || page.items.is_empty() && page.next_cursor.is_some() {
            bail!("Invalid history page during reference lookup");
        }
        for entry in page.items {
            if entry.sequence <= last_sequence || entry.sequence > sequence {
                bail!("Reference lookup left the selected Task revision");
            }
            last_sequence = entry.sequence;
            if matches_reference(&entry, reference) {
                return Ok(entry);
            }
        }
        let Some(next) = page.next_cursor else {
            break;
        };
        if !seen.insert(next.clone()) {
            bail!("History cursor repeated during reference lookup");
        }
        cursor = Some(next);
    }
    bail!("The referenced entry is unavailable in this Task revision")
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;
    use wingman_terminal::profile::Service;
    #[derive(Deserialize)]
    struct Fixture {
        task: Task,
        history: Page<HistoryEntry>,
    }
    fn fixture() -> Fixture {
        serde_json::from_str(include_str!("../tests/fixtures/web.json")).unwrap()
    }
    fn api() -> ServiceClient {
        ServiceClient::new("https://formation.example/api/v1", Service::Formation, None).unwrap()
    }
    fn read() -> WindowRead {
        WindowRead {
            path: "history".into(),
            cursor: None,
            history: vec![],
            selection: Selection::First,
        }
    }
    #[tokio::test]
    async fn a_late_history_page_cannot_replace_another_revision_of_the_same_task() {
        let f = fixture();
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state.bind(&f.task, api(), sender.clone());
        let old = Reply {
            tag: state.tag(),
            generation: state.window_generation,
            result: ResultKind::Window(read(), Ok(f.history)),
        };
        let mut historical = f.task.clone();
        historical.sequence = 4;
        state.bind(&historical, api(), sender);
        assert!(!state.accept(old));
        assert!(state.window.is_none());
        assert_eq!(state.sequence, 4);
    }
    #[tokio::test]
    async fn a_new_head_keeps_the_selected_entry_and_its_scroll_anchor() {
        let f = fixture();
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state.bind(&f.task, api(), sender);
        state.show(read(), f.history).unwrap();
        state.select(14);
        state.reader.set(&"line\n".repeat(200), 20);
        state.reader.scroll(50, 10);
        let anchor = state.reader.anchor();
        let id = state.current().unwrap().id.clone();
        let reply = Reply {
            tag: state.tag(),
            generation: 0,
            result: ResultKind::Head(Ok(20)),
        };
        assert!(state.accept(reply));
        assert_eq!(state.incoming(), 4);
        assert_eq!(state.current().unwrap().id, id);
        assert_eq!(state.reader.anchor(), anchor);
    }
    #[tokio::test]
    async fn failed_or_wrong_snapshot_pages_keep_the_last_history_and_selection() {
        let f = fixture();
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state.bind(&f.task, api(), sender);
        state.show(read(), f.history.clone()).unwrap();
        state.select(7);
        let id = state.current().unwrap().id.clone();
        let mut page = f.history;
        page.snapshot = "another snapshot".into();
        let mut next = read();
        next.cursor = Some("next".into());
        assert!(state.show(next, page).is_err());
        assert_eq!(state.current().unwrap().id, id);
        assert_eq!(state.selected, 7);
    }
}
