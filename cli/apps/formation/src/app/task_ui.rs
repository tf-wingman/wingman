//! Task-only navigation preserves its caller's board selection and reading position.

use super::*;

pub(super) struct Bookmark {
    task: Box<Task>,
    history: task_history::State,
    reader: Reader,
    revision: Option<u64>,
}
impl App {
    pub(super) fn reset_task(&mut self) {
        self.task_history.reset();
        self.task_revision = None;
        self.requested_revision = None;
        self.task_links = None;
        self.task_back.clear();
        self.history_area = Rect::default();
    }
    pub(super) fn install_task(&mut self, task: Box<Task>) -> Result<()> {
        if self
            .requested_revision
            .is_some_and(|sequence| sequence != task.sequence)
        {
            bail!("The Task response does not match the requested revision");
        }
        let client = self
            .client
            .clone()
            .ok_or_else(|| anyhow::anyhow!("Connect to Formation first"))?;
        self.task_history
            .bind(&task, client, self.task_sender.clone());
        self.task_revision = self.requested_revision;
        self.detail = Some(Detail::Task(task));
        self.error = None;
        Ok(())
    }
    pub(super) fn submit_task_revision(&mut self, values: &[String]) -> Result<()> {
        let sequence: u64 = values[0].trim().parse()?;
        if sequence == 0 || sequence > self.task_history.highest {
            bail!(
                "Select an entry sequence from 1 to {}",
                self.task_history.highest
            );
        }
        let id = self
            .detail_id
            .clone()
            .ok_or_else(|| anyhow::anyhow!("Open a Task first"))?;
        self.read_detail_at(id, true, Some(sequence));
        Ok(())
    }
    pub(super) fn task_action(&mut self, action: Action) -> Result<()> {
        let id = match &self.detail {
            Some(Detail::Task(task)) => task.id.clone(),
            _ => bail!("Load a Task before using its history"),
        };
        match action {
            Action::TaskHistory => {
                self.task_history.history_mode = true;
                self.detail_focus = true;
            }
            Action::TaskPayload => {
                self.task_history.history_mode = false;
                self.task_history.references.clear();
                self.task_history.cancel_reference();
            }
            Action::TaskRevision => {
                self.form_kind = FormKind::TaskRevision;
                self.form = Some(Form::new(
                    "Task revision",
                    [(
                        "Entry sequence".into(),
                        self.task_history.sequence.to_string(),
                    )],
                    "View revision",
                ));
            }
            Action::TaskCurrent => self.read_detail_at(id, true, None),
            Action::HistoryNext => {
                if let Some(client) = self.client.clone() {
                    self.task_history.next(client, self.task_sender.clone());
                }
            }
            Action::HistoryPrevious => {
                if let Some(client) = self.client.clone() {
                    self.task_history.previous(client, self.task_sender.clone());
                }
            }
            Action::EntryNext | Action::EntryPrevious => {
                if !self.task_history.references.is_empty() {
                    return Ok(());
                }
                let next = action == Action::EntryNext;
                let count = self
                    .task_history
                    .window
                    .as_ref()
                    .map_or(0, |page| page.items.len());
                if next
                    && self.task_history.selected + 1 >= count
                    && self
                        .task_history
                        .window
                        .as_ref()
                        .is_some_and(|page| page.next_cursor.is_some())
                {
                    self.task_action(Action::HistoryNext)?;
                } else if !next
                    && self.task_history.selected == 0
                    && self.task_history.can_previous()
                {
                    self.task_action(Action::HistoryPrevious)?;
                } else {
                    self.task_history.move_entry(if next { 1 } else { -1 });
                }
            }
            Action::Entry(id) => {
                if let Some(index) = self
                    .task_history
                    .window
                    .as_ref()
                    .and_then(|page| page.items.iter().position(|entry| entry.id == id))
                {
                    self.task_history.select(index);
                    self.detail_focus = true;
                }
            }
            Action::TaskLinks => self.open_task_links(),
            Action::TaskLink(index) => {
                let action = self
                    .task_links
                    .take()
                    .and_then(|(links, _)| links.get(index).map(|(_, action)| action.clone()))
                    .ok_or_else(|| anyhow::anyhow!("This link is no longer available"))?;
                self.action(action);
            }
            Action::EntryReference(ref id) | Action::EvaluationReference(ref id) => {
                if let Some(client) = self.client.clone() {
                    let reference = if matches!(action, Action::EntryReference(_)) {
                        task_history::Reference::Entry(id.clone())
                    } else {
                        task_history::Reference::Evaluation(id.clone())
                    };
                    self.task_history
                        .reference(reference, client, self.task_sender.clone());
                }
            }
            Action::LinkedTask(id) => self.link_task(id)?,
            _ => {}
        }
        Ok(())
    }
    fn open_task_links(&mut self) {
        let mut links = vec![];
        if let Some(entry) = self.task_history.displayed_entry() {
            for (kind, id) in &entry.links {
                let label = match kind.as_str() {
                    "evaluated_submission_id" => "Evaluated submission",
                    "findings_entry_id" => "Findings addressed",
                    "supersedes_entry_id" => "Supersedes",
                    "question_entry_id" => "Answers question",
                    "frozen_scope_entry_id" => "Frozen scope",
                    _ => kind,
                };
                links.push((
                    format!("{label} · {id}"),
                    Action::EntryReference(id.clone()),
                ));
            }
            if matches!(entry.kind.as_str(), "submitted" | "fix_submitted") {
                links.push((
                    "Evaluation of this submission".into(),
                    Action::EvaluationReference(entry.id.clone()),
                ));
            }
        }
        if let Some(Detail::Task(task)) = &self.detail {
            if let Some(id) = &task.successor_id {
                links.push((
                    format!("Successor Task · {id}"),
                    Action::LinkedTask(id.clone()),
                ));
            }
            for id in &task.related_task_ids {
                links.push((
                    format!("Related Task · {id}"),
                    Action::LinkedTask(id.clone()),
                ));
            }
        }
        if links.is_empty() {
            self.status = "No links in this entry or Task".into();
        } else {
            self.task_links = Some((links, 0));
        }
    }
    fn link_task(&mut self, id: String) -> Result<()> {
        if !matches!(self.detail, Some(Detail::Task(_))) {
            bail!("Open a Task first");
        }
        self.cancel_detail();
        self.task_history.cancel();
        let Some(Detail::Task(task)) = self.detail.take() else {
            unreachable!()
        };
        let bookmark = Bookmark {
            task,
            history: std::mem::take(&mut self.task_history),
            reader: std::mem::take(&mut self.reader),
            revision: self.task_revision,
        };
        if self.task_back.len() == 8 {
            self.task_back.remove(0);
        }
        self.task_back.push(bookmark);
        let selection = (self.board.lane, self.board.selected_id.clone());
        self.read_detail(id, true);
        self.board.lane = selection.0;
        self.board.selected_id = selection.1;
        Ok(())
    }
    pub(super) fn restore_task(&mut self) {
        let Some(bookmark) = self.task_back.pop() else {
            return;
        };
        self.cancel_detail();
        self.task_history.cancel();
        self.detail_id = Some(bookmark.task.id.clone());
        self.detail = Some(Detail::Task(bookmark.task));
        self.task_history = bookmark.history;
        self.reader = bookmark.reader;
        self.task_revision = bookmark.revision;
        self.task_links = None;
        self.detail_focus = true;
        self.error = None;
    }
    pub(super) fn task_links_key(&mut self, key: KeyEvent) {
        let Some((links, index)) = &mut self.task_links else {
            return;
        };
        match key.code {
            KeyCode::Up | KeyCode::Char('k') | KeyCode::BackTab => *index = index.saturating_sub(1),
            KeyCode::Down | KeyCode::Char('j') | KeyCode::Tab => {
                *index = (*index + 1).min(links.len().saturating_sub(1))
            }
            KeyCode::Enter => {
                let index = *index;
                self.action(Action::TaskLink(index));
            }
            KeyCode::Esc => self.action(Action::Back),
            _ => {}
        }
        self.dirty = true;
    }
    pub(super) fn task_scroll(&mut self, delta: isize) {
        let height = self.detail_area.height.saturating_sub(2).into();
        if let Some(reference) = self.task_history.references.last_mut() {
            reference.reader.scroll(delta, height);
        } else {
            self.task_history.reader.scroll(delta, height);
        }
    }
    pub(super) fn task_reader_edge(&mut self, end: bool) {
        let height = self.detail_area.height.saturating_sub(2).into();
        let reader = if let Some(reference) = self.task_history.references.last_mut() {
            &mut reference.reader
        } else {
            &mut self.task_history.reader
        };
        if end {
            reader.end(height);
        } else {
            reader.start();
        }
    }
}
