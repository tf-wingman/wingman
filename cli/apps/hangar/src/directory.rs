//! Bounded service directories reject superseded reads without owning terminal input.

use crate::model::{Conversation, Definition, Instance, NodePage, Record, query_path};
use anyhow::Result;
use std::collections::BTreeMap;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::api::{ApiFailure, Page, ServiceClient};
use wingman_terminal::cache::PageCache;

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Collection {
    Nodes,
    Instances,
    Groups,
    Harnesses,
    Conversations,
}

impl Collection {
    pub const ALL: [Self; 5] = [
        Self::Nodes,
        Self::Instances,
        Self::Groups,
        Self::Harnesses,
        Self::Conversations,
    ];

    pub fn path(self) -> &'static str {
        match self {
            Self::Nodes => "nodes",
            Self::Instances => "instances",
            Self::Groups => "groups",
            Self::Harnesses => "harnesses",
            Self::Conversations => "conversations",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Self::Nodes => "Nodes",
            Self::Instances => "Instances",
            Self::Groups => "Groups",
            Self::Harnesses => "Harnesses",
            Self::Conversations => "Conversations",
        }
    }

    pub fn filter_fields(self) -> &'static [(&'static str, &'static str)] {
        match self {
            Self::Nodes | Self::Groups | Self::Harnesses => &[],
            Self::Instances => &[
                ("node_id", "Node ID"),
                ("group_id", "Group ID"),
                ("template_id", "Template ID"),
                ("status", "Runtime status"),
            ],
            Self::Conversations => &[
                ("q", "Search stored entries"),
                ("agent_id", "Agent ID"),
                ("node_id", "Node ID"),
                ("task_id", "Task ID"),
                ("platform", "Platform"),
                ("kind", "Entry kind"),
                ("from", "From (UTC timestamp)"),
                ("until", "Until (UTC timestamp)"),
            ],
        }
    }
}

#[derive(Clone, Debug)]
pub struct DirectoryPage {
    pub items: Vec<Record>,
    pub next_cursor: Option<String>,
    pub as_of: String,
    pub snapshot: String,
    pub membership_etag: Option<String>,
}

impl DirectoryPage {
    fn map<T>(page: Page<T>, convert: impl Fn(T) -> Record) -> Self {
        Self {
            items: page.items.into_iter().map(convert).collect(),
            next_cursor: page.next_cursor,
            as_of: page.as_of,
            snapshot: page.snapshot,
            membership_etag: None,
        }
    }
}

pub struct Reply {
    pub collection: Collection,
    pub generation: u64,
    pub origin: String,
    pub path: String,
    pub result: Result<DirectoryPage>,
}

pub async fn read(
    client: &ServiceClient,
    collection: Collection,
    path: &str,
) -> Result<DirectoryPage> {
    Ok(match collection {
        Collection::Nodes => {
            let page: NodePage = client.get(path).await?;
            let mut mapped = DirectoryPage::map(page.page, Record::Node);
            mapped.membership_etag = Some(page.membership_etag);
            mapped
        }
        Collection::Instances => {
            DirectoryPage::map(client.get::<Page<Instance>>(path).await?, |instance| {
                Record::Instance(Box::new(instance))
            })
        }
        Collection::Groups | Collection::Harnesses => DirectoryPage::map(
            client.get::<Page<Definition>>(path).await?,
            Record::Definition,
        ),
        Collection::Conversations => DirectoryPage::map(
            client.get::<Page<Conversation>>(path).await?,
            Record::Conversation,
        ),
    })
}

pub struct Directory {
    pub collection: Collection,
    pub filters: BTreeMap<String, String>,
    pub page: Option<DirectoryPage>,
    pub selected: usize,
    pub loading: bool,
    pub error: Option<String>,
    pub expired: bool,
    cursor: Option<String>,
    history: Vec<Option<String>>,
    pages: PageCache<DirectoryPage>,
    generation: u64,
    origin: String,
    request: Option<JoinHandle<()>>,
}

impl Directory {
    pub fn new(collection: Collection) -> Self {
        Self {
            collection,
            filters: BTreeMap::new(),
            page: None,
            selected: 0,
            loading: false,
            error: None,
            expired: false,
            cursor: None,
            history: vec![],
            pages: PageCache::new(4),
            generation: 0,
            origin: String::new(),
            request: None,
        }
    }

    pub fn path(&self) -> String {
        query_path(
            self.collection.path(),
            &self.filters,
            self.cursor.as_deref(),
        )
    }

    pub fn current(&self) -> Option<&Record> {
        self.page.as_ref()?.items.get(self.selected)
    }

    pub fn load(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>, cached: bool) {
        self.cancel();
        self.set_origin(client.base.to_string());
        let path = self.path();
        if cached && let Some(page) = self.pages.get(&path).cloned() {
            self.show(page);
            self.error = None;
            return;
        }
        self.loading = true;
        self.error = None;
        let (collection, generation) = (self.collection, self.generation);
        let origin = self.origin.clone();
        self.request = Some(tokio::spawn(async move {
            let result = read(&client, collection, &path).await;
            let _ = sender
                .send(Reply {
                    collection,
                    generation,
                    origin,
                    path,
                    result,
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> bool {
        if reply.collection != self.collection
            || reply.generation != self.generation
            || reply.origin != self.origin
            || reply.path != self.path()
        {
            return false;
        }
        self.loading = false;
        match reply.result {
            Ok(page) => {
                self.pages.insert(reply.path, page.clone());
                self.show(page);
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

    fn show(&mut self, page: DirectoryPage) {
        let selected = self.current().map(|record| record.id().to_owned());
        self.selected = selected
            .and_then(|id| page.items.iter().position(|record| record.id() == id))
            .unwrap_or(0);
        self.page = Some(page);
    }

    pub fn cancel(&mut self) {
        self.generation += 1;
        self.loading = false;
        if let Some(request) = self.request.take() {
            request.abort();
        }
    }

    pub fn reset(&mut self) {
        self.cancel();
        self.page = None;
        self.selected = 0;
        self.pages.clear();
        self.origin.clear();
        self.cursor = None;
        self.history.clear();
        self.error = None;
        self.expired = false;
    }

    fn set_origin(&mut self, origin: String) {
        if !self.origin.is_empty() && self.origin != origin {
            self.reset();
        }
        self.origin = origin;
    }

    pub fn filter(&mut self, filters: BTreeMap<String, String>) {
        self.reset();
        self.filters = filters;
    }

    pub fn next_page(&mut self) -> bool {
        if self.loading {
            return false;
        }
        let Some(cursor) = self.page.as_ref().and_then(|page| page.next_cursor.clone()) else {
            return false;
        };
        self.cancel();
        self.history.push(self.cursor.take());
        if self.history.len() > 64 {
            self.history.remove(0);
        }
        self.cursor = Some(cursor);
        true
    }

    pub fn previous_page(&mut self) -> bool {
        let Some(cursor) = self.history.pop() else {
            return false;
        };
        self.cancel();
        self.cursor = cursor;
        true
    }

    pub fn first(&mut self) {
        self.cancel();
        self.cursor = None;
        self.history.clear();
        self.expired = false;
        self.pages.clear();
    }

    pub fn has_previous(&self) -> bool {
        self.cursor.is_some()
    }
    pub fn cache_len(&self) -> usize {
        self.pages.len()
    }
    pub fn history_len(&self) -> usize {
        self.history.len()
    }

    pub fn move_selection(&mut self, delta: isize) {
        let length = self.page.as_ref().map_or(0, |page| page.items.len());
        self.selected = self
            .selected
            .saturating_add_signed(delta)
            .min(length.saturating_sub(1));
    }
}

impl Drop for Directory {
    fn drop(&mut self) {
        self.cancel();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> DirectoryPage {
        let fixture: ValueFixture =
            serde_json::from_str(include_str!("../tests/fixtures/directory.json")).unwrap();
        DirectoryPage::map(fixture.nodes.page, Record::Node)
    }
    #[derive(serde::Deserialize)]
    struct ValueFixture {
        nodes: NodePage,
    }

    fn reply(directory: &Directory, generation: u64, result: Result<DirectoryPage>) -> Reply {
        Reply {
            collection: directory.collection,
            generation,
            origin: directory.origin.clone(),
            path: directory.path(),
            result,
        }
    }

    #[test]
    fn delayed_old_reads_cannot_replace_a_new_filter_or_endpoint() {
        let mut directory = Directory::new(Collection::Nodes);
        directory.origin = "https://first.example/api/v1/".into();
        let old = reply(&directory, directory.generation, Ok(sample()));
        directory.filter(BTreeMap::from([("node_id".into(), "different".into())]));
        assert!(!directory.accept(old));
        directory.origin = "https://first.example/api/v1/".into();
        let old = reply(&directory, directory.generation, Ok(sample()));
        directory.set_origin("https://second.example/api/v1/".into());
        assert!(!directory.accept(old));
        assert!(directory.page.is_none());
    }

    #[test]
    fn refreshed_rows_keep_the_selected_identity_and_failure_keeps_timestamped_records() {
        let mut directory = Directory::new(Collection::Nodes);
        directory.show(sample());
        directory.selected = 2;
        let id = directory.current().unwrap().id().to_owned();
        let mut fresh = sample();
        fresh.items.reverse();
        assert!(directory.accept(reply(&directory, directory.generation, Ok(fresh))));
        assert_eq!(directory.current().unwrap().id(), id);
        let as_of = directory.page.as_ref().unwrap().as_of.clone();
        assert!(directory.accept(reply(
            &directory,
            directory.generation,
            Err(anyhow::anyhow!("offline"))
        )));
        assert_eq!(directory.current().unwrap().id(), id);
        assert_eq!(directory.page.as_ref().unwrap().as_of, as_of);
        assert!(directory.error.as_deref().unwrap().contains("offline"));
    }

    #[test]
    fn large_directories_have_bounded_page_and_cursor_retention() {
        let mut directory = Directory::new(Collection::Nodes);
        for index in 0..1000 {
            let mut page = sample();
            page.next_cursor = Some(format!("after-{index}"));
            assert!(directory.accept(reply(&directory, directory.generation, Ok(page))));
            assert!(directory.next_page());
        }
        assert_eq!(directory.cache_len(), 4);
        assert_eq!(directory.history_len(), 64);
        directory.first();
        assert!(!directory.has_previous());
    }
}
