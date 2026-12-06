//! Project search pages stay bounded and do not delay local input.

use crate::model::{Project, query_path};
use anyhow::Result;
use std::collections::BTreeMap;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::api::{ApiFailure, Page, ServiceClient};
use wingman_terminal::cache::PageCache;

pub struct Reply {
    pub generation: u64,
    pub origin: String,
    pub path: String,
    pub result: Result<Page<Project>>,
}
pub struct State {
    pub query: String,
    pub page: Option<Page<Project>>,
    pub selected: usize,
    pub loading: bool,
    pub error: Option<String>,
    pub expired: bool,
    cursor: Option<String>,
    history: Vec<Option<String>>,
    pending: Option<(String, Option<String>, Vec<Option<String>>)>,
    pages: PageCache<Page<Project>>,
    generation: u64,
    origin: String,
    job: Option<JoinHandle<()>>,
}
impl Default for State {
    fn default() -> Self {
        Self {
            query: String::new(),
            page: None,
            selected: 0,
            loading: false,
            error: None,
            expired: false,
            cursor: None,
            history: vec![],
            pending: None,
            pages: PageCache::new(4),
            generation: 0,
            origin: String::new(),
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
        self.page = None;
        self.selected = 0;
        self.cursor = None;
        self.history.clear();
        self.pages.clear();
        self.error = None;
        self.expired = false;
    }
    pub fn filter(&mut self, query: String) {
        self.reset();
        self.query = query;
    }
    pub fn current(&self) -> Option<&Project> {
        self.page.as_ref()?.items.get(self.selected)
    }
    pub fn move_selection(&mut self, delta: isize) {
        let count = self.page.as_ref().map_or(0, |page| page.items.len());
        self.selected = self
            .selected
            .saturating_add_signed(delta)
            .min(count.saturating_sub(1));
    }
    pub fn fresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        self.load(client, sender, None, vec![], false);
    }
    pub fn next(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if let Some(cursor) = self.page.as_ref().and_then(|page| page.next_cursor.clone()) {
            let mut history = self.history.clone();
            history.push(self.cursor.clone());
            if history.len() > 64 {
                history.remove(0);
            }
            self.load(client, sender, Some(cursor), history, true);
        }
    }
    pub fn previous(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if self.cursor.is_some() {
            let mut history = self.history.clone();
            let cursor = history.pop().flatten();
            self.load(client, sender, cursor, history, true);
        }
    }
    pub fn can_previous(&self) -> bool {
        self.cursor.is_some()
    }
    pub fn previous_label(&self) -> &'static str {
        if self.history.len() > 1 {
            "Previous"
        } else {
            "First page"
        }
    }
    fn load(
        &mut self,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
        cursor: Option<String>,
        history: Vec<Option<String>>,
        cached: bool,
    ) {
        self.cancel();
        if self.origin != client.base.as_str() {
            self.reset();
            self.origin = client.base.to_string();
        }
        let filters = BTreeMap::from([("q".into(), self.query.clone())]);
        let path = query_path("projects", &filters, None, cursor.as_deref(), 50);
        self.pending = Some((path.clone(), cursor, history));
        self.error = None;
        if cached && let Some(page) = self.pages.get(&path).cloned() {
            self.show(page);
            return;
        }
        self.loading = true;
        let generation = self.generation;
        let origin = self.origin.clone();
        self.job = Some(tokio::spawn(async move {
            let result = client.get::<Page<Project>>(&path).await;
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
    fn show(&mut self, page: Page<Project>) {
        let selected = self.current().map(|row| row.id.clone());
        self.selected = selected
            .and_then(|id| page.items.iter().position(|row| row.id == id))
            .unwrap_or(0);
        let (_, cursor, history) = self.pending.take().unwrap();
        self.cursor = cursor;
        self.history = history;
        self.page = Some(page);
        self.loading = false;
        self.error = None;
        self.expired = false;
    }
    pub fn accept(&mut self, reply: Reply) -> bool {
        if reply.generation != self.generation
            || reply.origin != self.origin
            || self
                .pending
                .as_ref()
                .is_none_or(|(path, ..)| *path != reply.path)
        {
            return false;
        }
        self.loading = false;
        self.job = None;
        match reply.result {
            Ok(page) if page.items.len() <= 50 => {
                self.pages.insert(reply.path, page.clone());
                self.show(page);
            }
            Ok(_) => {
                self.pending = None;
                self.error = Some("The Project page exceeded its requested limit".into());
            }
            Err(error) => {
                self.pending = None;
                self.expired = error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|error| error.status == 410);
                self.error = Some(format!("{error:#}"));
            }
        }
        true
    }
}
impl Drop for State {
    fn drop(&mut self) {
        self.cancel();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;
    use wingman_terminal::profile::Service;
    #[derive(Deserialize)]
    struct Fixture {
        projects: Page<Project>,
    }
    fn page() -> Page<Project> {
        serde_json::from_str::<Fixture>(include_str!("../tests/fixtures/web.json"))
            .unwrap()
            .projects
    }
    fn api() -> ServiceClient {
        ServiceClient::new(
            "https://formation.example/control/api/v1",
            Service::Formation,
            None,
        )
        .unwrap()
    }
    fn reply(state: &State, result: Result<Page<Project>>) -> Reply {
        Reply {
            generation: state.generation,
            origin: state.origin.clone(),
            path: state.pending.as_ref().unwrap().0.clone(),
            result,
        }
    }
    #[tokio::test]
    async fn search_change_rejects_delayed_result_and_failed_refresh_keeps_observed_selection() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state.fresh(api(), sender.clone());
        let old = reply(&state, Ok(page()));
        state.filter("Ledger".into());
        state.fresh(api(), sender.clone());
        assert!(!state.accept(old));
        assert!(state.page.is_none());
        state.accept(reply(&state, Ok(page())));
        state.selected = 1;
        let selected = state.current().unwrap().id.clone();
        let observed = state.page.as_ref().unwrap().as_of.clone();
        state.fresh(api(), sender);
        state.accept(reply(&state, Err(anyhow::anyhow!("Offline"))));
        assert_eq!(state.current().unwrap().id, selected);
        assert_eq!(state.page.as_ref().unwrap().as_of, observed);
    }
}
