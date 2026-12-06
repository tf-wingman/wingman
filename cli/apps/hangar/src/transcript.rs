//! Immutable transcript windows and an explicit latest action leave a reader's anchor alone.

use crate::model::{Entry, EntryWindow};
use anyhow::Result;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{api::ServiceClient, reader::Reader};

#[derive(Clone, Debug)]
pub enum WindowAnchor {
    Latest,
    Around(u64),
    Cursor(String),
}

#[derive(Clone, Copy)]
pub enum Selection {
    First,
    Last,
    Sequence(u64),
}

pub enum ResultKind {
    Window(Selection, Result<EntryWindow>),
    Head(Result<EntryWindow>),
}

pub struct Reply {
    pub id: String,
    pub origin: String,
    pub generation: u64,
    pub result: ResultKind,
}

#[derive(Default)]
pub struct Transcript {
    pub id: Option<String>,
    pub window: Option<EntryWindow>,
    pub selected: usize,
    pub reader: Reader,
    pub loading: bool,
    pub error: Option<String>,
    pub latest_error: Option<String>,
    pub highest: u64,
    seen: Option<u64>,
    generation: u64,
    origin: String,
    request: Option<JoinHandle<()>>,
    head: Option<JoinHandle<()>>,
}

impl Transcript {
    pub fn open(
        &mut self,
        id: String,
        anchor: Option<u64>,
        known_latest: Option<u64>,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
    ) {
        self.reset();
        self.id = Some(id);
        self.origin = client.base.to_string();
        self.seen = known_latest;
        self.highest = known_latest.unwrap_or(0);
        self.load(
            anchor.map_or(WindowAnchor::Latest, WindowAnchor::Around),
            anchor.map_or(Selection::Last, Selection::Sequence),
            client.clone(),
            sender.clone(),
        );
        self.poll(client, sender);
    }

    pub fn current(&self) -> Option<&Entry> {
        self.window.as_ref()?.items.get(self.selected)
    }
    pub fn incoming(&self) -> u64 {
        self.seen
            .map_or(0, |seen| self.highest.saturating_sub(seen))
    }

    pub fn load(
        &mut self,
        anchor: WindowAnchor,
        selection: Selection,
        client: ServiceClient,
        sender: mpsc::Sender<Reply>,
    ) {
        let Some(id) = self.id.clone() else {
            return;
        };
        if let Some(request) = self.request.take() {
            request.abort();
        }
        self.generation += 1;
        self.loading = true;
        self.error = None;
        let mut query = url::form_urlencoded::Serializer::new(String::new());
        query.append_pair("limit", "50");
        match anchor {
            WindowAnchor::Latest => {}
            WindowAnchor::Around(sequence) => {
                query.append_pair("around", &sequence.to_string());
            }
            WindowAnchor::Cursor(cursor) => {
                query.append_pair("cursor", &cursor);
            }
        }
        let path = format!("conversations/{id}/entries?{}", query.finish());
        let (generation, origin) = (self.generation, client.base.to_string());
        self.request = Some(tokio::spawn(async move {
            let result = client.get(&path).await;
            let _ = sender
                .send(Reply {
                    id,
                    generation,
                    origin,
                    result: ResultKind::Window(selection, result),
                })
                .await;
        }));
    }

    pub fn poll(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        let Some(id) = self.id.clone() else {
            return;
        };
        if self.head.as_ref().is_some_and(|task| !task.is_finished()) {
            return;
        }
        let (generation, origin) = (self.generation, client.base.to_string());
        self.head = Some(tokio::spawn(async move {
            let result = client
                .get(&format!("conversations/{id}/entries?limit=1"))
                .await;
            let _ = sender
                .send(Reply {
                    id,
                    generation,
                    origin,
                    result: ResultKind::Head(result),
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> bool {
        if self.id.as_ref() != Some(&reply.id)
            || self.origin != reply.origin
            || self.generation != reply.generation
        {
            return false;
        }
        match reply.result {
            ResultKind::Window(selection, result) => {
                self.loading = false;
                match result {
                    Ok(window) => {
                        let previous = self.current().map(|entry| entry.id.clone());
                        self.selected = match selection {
                            Selection::First => 0,
                            Selection::Last => window.items.len().saturating_sub(1),
                            Selection::Sequence(sequence) => window
                                .items
                                .iter()
                                .position(|entry| entry.sequence == sequence)
                                .unwrap_or(0),
                        };
                        self.window = Some(window);
                        if self.current().map(|entry| &entry.id) != previous.as_ref() {
                            self.reader.start();
                        }
                        self.error = None;
                    }
                    Err(error) => self.error = Some(format!("{error:#}")),
                }
                true
            }
            ResultKind::Head(Ok(window)) => {
                let highest = window.items.last().map_or(0, |entry| entry.sequence);
                let changed =
                    (self.seen.is_some() && highest != self.highest) || self.latest_error.is_some();
                self.latest_error = None;
                self.seen.get_or_insert(highest);
                self.highest = highest;
                changed
            }
            ResultKind::Head(Err(error)) => {
                let message = format!("Latest observation failed: {error:#}");
                if self.latest_error.as_ref() == Some(&message) {
                    return false;
                }
                self.latest_error = Some(message);
                true
            }
        }
    }

    pub fn latest(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        self.seen = Some(self.highest);
        self.load(WindowAnchor::Latest, Selection::Last, client, sender);
    }

    pub fn refresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        let sequence = self.current().map(|entry| entry.sequence);
        self.load(
            sequence.map_or(WindowAnchor::Latest, WindowAnchor::Around),
            sequence.map_or(Selection::Last, Selection::Sequence),
            client,
            sender,
        );
    }

    pub fn page(&mut self, newer: bool, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        let cursor = self.window.as_ref().and_then(|window| {
            if newer {
                window.next_cursor.clone()
            } else {
                window.previous_cursor.clone()
            }
        });
        if let Some(cursor) = cursor {
            self.load(
                WindowAnchor::Cursor(cursor),
                if newer {
                    Selection::First
                } else {
                    Selection::Last
                },
                client,
                sender,
            );
        }
    }

    pub fn select(&mut self, index: usize) {
        self.selected = index.min(
            self.window
                .as_ref()
                .map_or(0, |window| window.items.len().saturating_sub(1)),
        );
        self.reader.start();
    }

    pub fn reset(&mut self) {
        self.generation += 1;
        if let Some(request) = self.request.take() {
            request.abort();
        }
        if let Some(head) = self.head.take() {
            head.abort();
        }
        self.id = None;
        self.origin.clear();
        self.window = None;
        self.selected = 0;
        self.reader = Reader::default();
        self.loading = false;
        self.error = None;
        self.latest_error = None;
        self.highest = 0;
        self.seen = None;
    }
}

impl Drop for Transcript {
    fn drop(&mut self) {
        self.reset();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn window(sequence: u64) -> EntryWindow {
        serde_json::from_value(json!({"items": [{"id": format!("entry-{sequence}"), "sequence": sequence, "kind": "result", "at": "2026-12-06T03:00:00Z", "actor": {"kind": "agent"}, "text": "Repeated message", "attachments": []}], "previous_cursor": null, "next_cursor": null, "as_of": "2026-12-06T03:00:00Z", "snapshot": "snapshot"})).unwrap()
    }
    fn reply(transcript: &Transcript, result: ResultKind) -> Reply {
        Reply {
            id: transcript.id.clone().unwrap(),
            origin: transcript.origin.clone(),
            generation: transcript.generation,
            result,
        }
    }
    fn observed(id: &str, seen: Option<u64>) -> Transcript {
        Transcript {
            id: Some(id.into()),
            window: None,
            selected: 0,
            reader: Reader::default(),
            loading: false,
            error: None,
            latest_error: None,
            highest: seen.unwrap_or(0),
            seen,
            generation: 0,
            origin: String::new(),
            request: None,
            head: None,
        }
    }

    #[test]
    fn incoming_entries_do_not_replace_history_or_move_the_reader() {
        let mut transcript = observed("conversation", Some(30));
        transcript.accept(reply(
            &transcript,
            ResultKind::Window(Selection::First, Ok(window(10))),
        ));
        transcript.reader.set("history\nline two\nline three", 20);
        transcript.reader.scroll(1, 1);
        let anchor = transcript.reader.anchor();
        assert!(transcript.accept(reply(&transcript, ResultKind::Head(Ok(window(31))))));
        assert_eq!(transcript.incoming(), 1);
        assert_eq!(transcript.current().unwrap().sequence, 10);
        assert_eq!(transcript.reader.anchor(), anchor);
        assert!(transcript.accept(reply(
            &transcript,
            ResultKind::Head(Err(anyhow::anyhow!("offline")))
        )));
        assert!(transcript.latest_error.is_some());
        assert!(transcript.accept(reply(&transcript, ResultKind::Head(Ok(window(31))))));
        assert!(transcript.latest_error.is_none());
        assert!(!transcript.accept(reply(&transcript, ResultKind::Head(Ok(window(31))))));
    }

    #[test]
    fn a_switched_conversation_rejects_an_old_response_even_with_matching_text() {
        let mut transcript = observed("first", None);
        let old = reply(
            &transcript,
            ResultKind::Window(Selection::First, Ok(window(1))),
        );
        transcript.reset();
        transcript.id = Some("second".into());
        assert!(!transcript.accept(old));
        assert!(transcript.window.is_none());
    }
}
