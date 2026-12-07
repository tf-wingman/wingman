//! One captured board, independent bounded lane pages, and cancellable HTTPS reads.

use crate::model::{Board, LaneCode, TaskCard, query_path};
use anyhow::{Result, bail};
use std::collections::{BTreeMap, BTreeSet};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::api::{ApiFailure, Page, ServiceClient};

pub struct LanePage {
    pub items: Vec<TaskCard>,
    pub next_cursor: Option<String>,
    cursor: Option<String>,
    history: Vec<Option<String>>,
}

#[derive(Clone)]
enum Read {
    Capture,
    Lane {
        lane: LaneCode,
        cursor: String,
        history: Vec<Option<String>>,
    },
}
pub enum Data {
    Capture(Box<Board>, Option<Page<TaskCard>>),
    Lane(Page<TaskCard>),
}
pub struct Reply {
    pub generation: u64,
    pub origin: String,
    pub path: String,
    pub result: Result<Data>,
}

pub struct State {
    pub board: Option<Board>,
    pub filters: BTreeMap<String, String>,
    pub lane: LaneCode,
    pub pages: BTreeMap<LaneCode, LanePage>,
    pub selected_id: Option<String>,
    pub selection_removed: bool,
    pub loading: bool,
    pub error: Option<String>,
    pub expired: bool,
    generation: u64,
    origin: String,
    pending: Option<(String, Read)>,
    job: Option<JoinHandle<()>>,
}

impl Default for State {
    fn default() -> Self {
        Self {
            board: None,
            filters: BTreeMap::new(),
            lane: LaneCode::Queue,
            pages: BTreeMap::new(),
            selected_id: None,
            selection_removed: false,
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
        self.board = None;
        self.pages.clear();
        self.selected_id = None;
        self.selection_removed = false;
        self.error = None;
        self.expired = false;
    }
    pub fn set_filters(&mut self, filters: BTreeMap<String, String>) {
        self.reset();
        self.filters = filters;
    }
    pub fn current(&self) -> Option<&TaskCard> {
        let rows = &self.pages.get(&self.lane)?.items;
        rows.iter()
            .find(|row| Some(&row.id) == self.selected_id.as_ref())
    }
    pub fn select(&mut self, lane: LaneCode, index: usize) {
        let next = self
            .pages
            .get(&lane)
            .and_then(|page| page.items.get(index))
            .map(|row| row.id.clone());
        if self.board.is_some()
            && (next != self.selected_id || lane != self.lane)
            && matches!(self.pending, Some((_, Read::Capture)))
        {
            self.cancel();
        }
        self.selected_id = next;
        self.lane = lane;
        self.selection_removed = false;
    }
    pub fn select_lane(&mut self, lane: LaneCode) {
        self.select(lane, 0);
    }
    pub fn fresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        self.load(client, sender, Read::Capture);
    }
    pub fn next(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if let Some(page) = self.pages.get(&self.lane)
            && let Some(cursor) = &page.next_cursor
        {
            let mut history = page.history.clone();
            history.push(page.cursor.clone());
            if history.len() > 64 {
                history.remove(0);
            }
            self.load(
                client,
                sender,
                Read::Lane {
                    lane: self.lane,
                    cursor: cursor.clone(),
                    history,
                },
            );
        }
    }
    pub fn previous(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if self.loading {
            return;
        }
        if let Some(page) = self.pages.get(&self.lane)
            && page.cursor.is_some()
        {
            let mut history = page.history.clone();
            if let Some(Some(cursor)) = history.pop() {
                self.load(
                    client,
                    sender,
                    Read::Lane {
                        lane: self.lane,
                        cursor,
                        history,
                    },
                );
            } else {
                self.first();
            }
        }
    }
    pub fn first(&mut self) {
        self.cancel();
        if let Some(lane) = self
            .board
            .as_ref()
            .and_then(|board| board.lanes.iter().find(|lane| lane.code == self.lane))
        {
            self.pages.insert(
                self.lane,
                LanePage {
                    items: lane.items.clone(),
                    next_cursor: lane.next_cursor.clone(),
                    cursor: None,
                    history: vec![],
                },
            );
            self.select_lane(self.lane);
        }
    }
    pub fn can_previous(&self) -> bool {
        self.pages
            .get(&self.lane)
            .is_some_and(|page| page.cursor.is_some())
    }
    pub fn previous_label(&self) -> &'static str {
        if self
            .pages
            .get(&self.lane)
            .is_some_and(|page| page.history.len() > 1)
        {
            "Previous"
        } else {
            "First page"
        }
    }
    fn load(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>, read: Read) {
        self.cancel();
        if self.origin != client.base.as_str() {
            self.reset();
            self.origin = client.base.to_string();
        }
        let mut filters = self.filters.clone();
        let path = match &read {
            Read::Capture => {
                if let Some(id) = &self.selected_id {
                    filters.insert("selected_task_id".into(), id.clone());
                }
                query_path(
                    "board",
                    &filters,
                    self.filters.get("snapshot").map(String::as_str),
                    None,
                    25,
                )
            }
            Read::Lane { lane, cursor, .. } => {
                let Some(board) = &self.board else {
                    return;
                };
                filters.insert("lane".into(), lane.code().into());
                query_path("tasks", &filters, Some(&board.snapshot), Some(cursor), 25)
            }
        };
        self.pending = Some((path.clone(), read.clone()));
        self.loading = true;
        self.error = None;
        let generation = self.generation;
        let origin = self.origin.clone();
        self.job = Some(tokio::spawn(async move {
            let result = match read {
                Read::Capture => capture(&client, &path, filters).await,
                Read::Lane { .. } => client.get::<Page<TaskCard>>(&path).await.map(Data::Lane),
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
            || self
                .pending
                .as_ref()
                .is_none_or(|(path, _)| *path != reply.path)
        {
            return false;
        }
        let (_, read) = self.pending.take().unwrap();
        self.loading = false;
        self.job = None;
        let result = reply.result.and_then(|data| self.install(read, data));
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
    fn install(&mut self, read: Read, data: Data) -> Result<()> {
        match (read, data) {
            (Read::Capture, Data::Capture(board, selected_page)) => {
                if self
                    .filters
                    .get("snapshot")
                    .is_some_and(|id| *id != board.snapshot)
                {
                    bail!("The board does not match the requested drill-down snapshot");
                }
                let mut codes = BTreeSet::new();
                let mut ids = BTreeSet::new();
                for lane in &board.lanes {
                    if !codes.insert(lane.code)
                        || lane.items.len() > 25
                        || lane.items.iter().any(|row| {
                            row.status.lane() != lane.code || !ids.insert(row.id.clone())
                        })
                    {
                        bail!("The board returned inconsistent lane records");
                    }
                }
                if codes.len() != 6 {
                    bail!("The board did not return all six lanes");
                }
                let mut pages: BTreeMap<_, _> = board
                    .lanes
                    .iter()
                    .map(|lane| {
                        (
                            lane.code,
                            LanePage {
                                items: lane.items.clone(),
                                next_cursor: lane.next_cursor.clone(),
                                cursor: None,
                                history: vec![],
                            },
                        )
                    })
                    .collect();
                if let Some(page) = selected_page {
                    let location = board
                        .selected_page
                        .as_ref()
                        .ok_or_else(|| anyhow::anyhow!("Missing selected page location"))?;
                    validate_page(&board, location.lane, &page)?;
                    if !page
                        .items
                        .iter()
                        .any(|row| Some(&row.id) == self.selected_id.as_ref())
                    {
                        bail!("Selected page does not contain the requested Task");
                    }
                    pages.insert(
                        location.lane,
                        LanePage {
                            items: page.items,
                            next_cursor: page.next_cursor,
                            cursor: location.cursor.clone(),
                            history: vec![],
                        },
                    );
                }
                self.pages = pages;
                if let Some((lane, _)) = self.pages.iter().find(|(_, page)| {
                    page.items
                        .iter()
                        .any(|row| Some(&row.id) == self.selected_id.as_ref())
                }) {
                    self.lane = *lane;
                    self.selection_removed = false;
                } else {
                    let removed = self.selected_id.is_some();
                    self.select_lane(self.lane);
                    self.selection_removed = removed;
                }
                self.board = Some(*board);
            }
            (
                Read::Lane {
                    lane,
                    cursor,
                    history,
                },
                Data::Lane(page),
            ) => {
                let Some(board) = &self.board else {
                    bail!("The lane has no board snapshot");
                };
                validate_page(board, lane, &page)?;
                self.pages.insert(
                    lane,
                    LanePage {
                        items: page.items,
                        next_cursor: page.next_cursor,
                        cursor: Some(cursor),
                        history,
                    },
                );
                if self.lane == lane {
                    self.select_lane(lane);
                }
            }
            _ => bail!("The service returned a different kind of board response"),
        }
        Ok(())
    }
}
async fn capture(
    client: &ServiceClient,
    path: &str,
    mut filters: BTreeMap<String, String>,
) -> Result<Data> {
    let board: Board = client.get(path).await?;
    let page = if let Some(location) = &board.selected_page
        && let Some(cursor) = &location.cursor
    {
        filters.remove("selected_task_id");
        filters.insert("lane".into(), location.lane.code().into());
        let path = query_path("tasks", &filters, Some(&board.snapshot), Some(cursor), 25);
        Some(client.get(&path).await?)
    } else {
        None
    };
    Ok(Data::Capture(Box::new(board), page))
}

fn validate_page(board: &Board, lane: LaneCode, page: &Page<TaskCard>) -> Result<()> {
    if page.snapshot != board.snapshot
        || page.as_of != board.as_of
        || page.items.len() > 25
        || page.items.iter().any(|row| row.status.lane() != lane)
        || page
            .items
            .iter()
            .map(|row| &row.id)
            .collect::<BTreeSet<_>>()
            .len()
            != page.items.len()
    {
        bail!("The lane page does not match the displayed board snapshot");
    }
    Ok(())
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
        board: Board,
    }
    fn board() -> Board {
        serde_json::from_str::<Fixture>(include_str!("../tests/fixtures/web.json"))
            .unwrap()
            .board
    }
    fn client(endpoint: &str) -> ServiceClient {
        ServiceClient::new(endpoint, Service::Formation, None).unwrap()
    }
    fn reply(state: &State, data: Result<Data>) -> Reply {
        Reply {
            generation: state.generation,
            origin: state.origin.clone(),
            path: state.pending.as_ref().unwrap().0.clone(),
            result: data,
        }
    }
    #[tokio::test]
    async fn report_drilldown_requests_and_requires_its_captured_snapshot() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        let expected = board();
        state
            .filters
            .insert("snapshot".into(), expected.snapshot.clone());
        state.fresh(client("https://formation.example/api/v1"), sender.clone());
        let path = &state.pending.as_ref().unwrap().0;
        let url = url::Url::parse(&format!("https://formation.example/{path}")).unwrap();
        assert!(
            url.query_pairs()
                .any(|(key, value)| key == "snapshot" && value == expected.snapshot)
        );
        let mut wrong = expected.clone();
        wrong.snapshot = "a newer snapshot".into();
        state.accept(reply(&state, Ok(Data::Capture(Box::new(wrong), None))));
        assert!(state.board.is_none());
        assert!(
            state
                .error
                .as_ref()
                .unwrap()
                .contains("drill-down snapshot")
        );
        state.fresh(client("https://formation.example/api/v1"), sender);
        state.accept(reply(
            &state,
            Ok(Data::Capture(Box::new(expected.clone()), None)),
        ));
        assert_eq!(state.board.as_ref().unwrap().snapshot, expected.snapshot);
    }
    #[tokio::test]
    async fn previous_project_and_endpoint_responses_cannot_replace_the_current_board() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        state.fresh(client("https://old.example/api/v1"), sender.clone());
        let late = reply(&state, Ok(Data::Capture(Box::new(board()), None)));
        state.set_filters(BTreeMap::from([("project_id".into(), "current".into())]));
        state.fresh(client("https://new.example/control/api/v1"), sender);
        assert!(!state.accept(late));
        assert!(state.board.is_none());
        assert!(state.loading);
        let current = reply(&state, Ok(Data::Capture(Box::new(board()), None)));
        assert!(state.accept(current));
        assert_eq!(state.board.as_ref().unwrap().lanes.len(), 6);
    }
    #[tokio::test]
    async fn failed_or_wrong_snapshot_page_retains_the_timestamp_cursor_and_selection() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        let api = client("https://formation.example/api/v1");
        state.fresh(api.clone(), sender.clone());
        state.accept(reply(&state, Ok(Data::Capture(Box::new(board()), None))));
        state.select(LaneCode::Queue, 3);
        let selected = state.selected_id.clone();
        let observed = state.board.as_ref().unwrap().as_of.clone();
        state.next(api.clone(), sender.clone());
        let path = state.pending.as_ref().unwrap().0.clone();
        assert!(path.contains("snapshot="));
        assert!(path.contains("lane=queue"));
        state.accept(reply(
            &state,
            Err(anyhow::anyhow!("Connection interrupted")),
        ));
        assert_eq!(state.selected_id, selected);
        assert_eq!(state.board.as_ref().unwrap().as_of, observed);
        assert!(!state.can_previous());
        state.next(api, sender);
        let items = state.pages[&LaneCode::Queue].items.clone();
        let wrong = Page {
            items,
            next_cursor: None,
            as_of: observed,
            snapshot: "another snapshot".into(),
        };
        state.accept(reply(&state, Ok(Data::Lane(wrong))));
        assert!(state.error.as_deref().unwrap().contains("does not match"));
        assert_eq!(state.selected_id, selected);
        assert!(!state.can_previous());
    }
    #[tokio::test]
    async fn large_lane_paging_retains_only_current_windows_and_bounded_previous_cursors() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        let api = client("https://formation.example/api/v1");
        state.fresh(api.clone(), sender.clone());
        state.accept(reply(&state, Ok(Data::Capture(Box::new(board()), None))));
        let first_ids = state.board.as_ref().unwrap().lanes[0]
            .items
            .iter()
            .map(|task| task.id.clone())
            .collect::<Vec<_>>();
        for index in 0..100 {
            state.next(api.clone(), sender.clone());
            let page = Page {
                items: vec![state.pages[&LaneCode::Queue].items[0].clone()],
                next_cursor: Some(format!("opaque page {}", index + 1)),
                snapshot: state.board.as_ref().unwrap().snapshot.clone(),
                as_of: state.board.as_ref().unwrap().as_of.clone(),
            };
            state.accept(reply(&state, Ok(Data::Lane(page))));
            assert_eq!(state.pages.len(), 6);
            assert!(state.pages[&LaneCode::Queue].history.len() <= 64);
            assert_eq!(state.pages[&LaneCode::Queue].items.len(), 1);
        }
        assert_eq!(state.pages[&LaneCode::Queue].history.len(), 64);
        state.first();
        assert_eq!(
            state.pages[&LaneCode::Queue]
                .items
                .iter()
                .map(|task| task.id.clone())
                .collect::<Vec<_>>(),
            first_ids
        );
        assert!(!state.can_previous());
    }
    #[tokio::test]
    async fn refresh_cannot_leave_an_invisible_task_selected_and_openable() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        let api = client("https://formation.example/api/v1");
        state.fresh(api.clone(), sender.clone());
        state.accept(reply(&state, Ok(Data::Capture(Box::new(board()), None))));
        let old = state.selected_id.clone();
        let mut changed = board();
        changed.lanes[0].items.remove(0);
        changed.lanes[0].total -= 1;
        changed.snapshot = "new snapshot".into();
        state.fresh(api, sender);
        state.accept(reply(&state, Ok(Data::Capture(Box::new(changed), None))));
        assert!(state.selection_removed);
        assert_ne!(state.selected_id, old);
        assert_eq!(
            Some(&state.current().unwrap().id),
            state.selected_id.as_ref()
        );
    }
    #[tokio::test]
    async fn refresh_keeps_a_selected_task_when_it_moves_to_another_lane() {
        let (sender, _) = mpsc::channel(8);
        let mut state = State::default();
        let api = client("https://formation.example/api/v1");
        state.fresh(api.clone(), sender.clone());
        state.accept(reply(&state, Ok(Data::Capture(Box::new(board()), None))));
        let mut changed = board();
        let mut task = changed.lanes[0].items.remove(0);
        state.selected_id = Some(task.id.clone());
        task.status = crate::model::Status::InProgress;
        changed.lanes[0].total -= 1;
        changed.lanes[1].total += 1;
        changed.lanes[1].items.push(task);
        changed.snapshot = "new snapshot".into();
        state.fresh(api, sender);
        state.accept(reply(&state, Ok(Data::Capture(Box::new(changed), None))));
        assert_eq!(state.lane, LaneCode::Work);
        assert_eq!(
            state.current().unwrap().status,
            crate::model::Status::InProgress
        );
    }
}
