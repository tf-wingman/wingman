//! Small Formation view and commands associated with one Coding Conversation.

use crate::{
    App, Scope, WriteReply,
    direct::rejection,
    model::{label, page_path},
};
use anyhow::{Result, ensure};
use std::{collections::VecDeque, time::Duration};
use tokio::{task::JoinHandle, time::Instant};
use uuid::Uuid;
use wingman_client::{
    api::{Page, ServiceClient},
    coding::Attachment,
    formation::{
        ProjectRequest, Question, Task, TaskReceipt, annotate, change_task, request_project,
    },
    profile::{ConnectionSettings, Service},
};
use wingman_terminal::{
    form::{Form, FormAction},
    reader::Reader,
};

#[derive(Clone, Eq, PartialEq)]
pub enum Target {
    Project { id: String, manager: String },
    Task(String),
}

impl Target {
    fn id(&self) -> &str {
        match self {
            Self::Project { id, .. } | Self::Task(id) => id,
        }
    }
}

pub enum Records {
    Project(Page<ProjectRequest>, Option<ProjectRequest>),
    Task(Box<Task>, Page<Question>),
}

impl Records {
    fn next(&self) -> Option<String> {
        match self {
            Self::Project(page, _) => page.next_cursor.clone(),
            Self::Task(_, page) => page.next_cursor.clone(),
        }
    }
}

pub struct Loaded {
    client: ServiceClient,
    web: Option<String>,
    records: Records,
    page: PageMove,
    cursor: Option<String>,
}

#[derive(Clone, Copy)]
pub enum PageMove {
    First,
    Current,
    Previous,
    Next,
}

#[derive(Default)]
pub struct Managed {
    pub target: Option<Target>,
    pub records: Option<Records>,
    pub web: Option<String>,
    pub unavailable: Option<String>,
    pub dialog: Option<Dialog>,
    pub job: Option<JoinHandle<Result<Loaded>>>,
    pub due: Option<Instant>,
    pub notice: Option<String>,
    connection: Option<ServiceClient>,
    cursor: Option<String>,
    back: VecDeque<Option<String>>,
    receipt: Option<ProjectRequest>,
}

impl Managed {
    pub fn clear(&mut self) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
        *self = Self::default();
    }

    pub fn previous_available(&self) -> bool {
        !self.back.is_empty()
    }

    pub fn next_available(&self) -> bool {
        self.records
            .as_ref()
            .is_some_and(|records| records.next().is_some())
    }

    pub fn loading(&self) -> bool {
        self.job.is_some()
    }

    pub fn load(&mut self, settings: &ConnectionSettings, page: PageMove) {
        let Some(target) = self.target.clone() else {
            return;
        };
        let Some(base) = settings.url.clone() else {
            self.unavailable = Some("Formation endpoint is missing from this profile".into());
            return;
        };
        let cursor = match page {
            PageMove::First => None,
            PageMove::Current => self.cursor.clone(),
            PageMove::Previous => match self.back.back() {
                Some(cursor) => cursor.clone(),
                None => return,
            },
            PageMove::Next => match self.records.as_ref().and_then(Records::next) {
                Some(cursor) => Some(cursor),
                None => return,
            },
        };
        if let Some(job) = self.job.take() {
            job.abort();
        }
        self.due = None;
        let connection = self.connection.clone();
        let web = self.web.clone();
        let ca = settings.ca_file.clone();
        let receipt = self.receipt.clone();
        self.job = Some(tokio::spawn(async move {
            let (client, web) = match connection {
                Some(client) => (client, web),
                None => {
                    let client = ServiceClient::new(&base, Service::Formation, ca.as_deref())?;
                    let meta = client.connect().await?;
                    let web = meta.public_web_bases.get("formation").cloned().flatten();
                    (client, web)
                }
            };
            let records = match &target {
                Target::Project { id, manager } => {
                    let path =
                        page_path(&format!("projects/{id}/requests"), None, cursor.as_deref());
                    let requests: Page<ProjectRequest> = client.get(&path).await?;
                    ensure!(
                        requests
                            .items
                            .iter()
                            .all(|item| item.project_id == *id && item.manager_id == *manager),
                        "Formation returned another Project or manager"
                    );
                    let latest = match receipt
                        .as_ref()
                        .or_else(|| cursor.is_none().then(|| requests.items.first()).flatten())
                    {
                        Some(item) if watching(item) => {
                            let refreshed: ProjectRequest = client
                                .get(&format!("projects/{id}/requests/{}", item.request_id))
                                .await?;
                            ensure!(
                                refreshed.request_id == item.request_id
                                    && refreshed.project_id == *id
                                    && refreshed.manager_id == *manager,
                                "Formation returned another Project request"
                            );
                            Some(refreshed)
                        }
                        Some(item) => Some(item.clone()),
                        None => None,
                    };
                    Records::Project(requests, latest)
                }
                Target::Task(id) => {
                    let questions =
                        page_path(&format!("tasks/{id}/questions"), None, cursor.as_deref());
                    let path = format!("tasks/{id}");
                    let (task, questions): (Task, Page<Question>) =
                        tokio::try_join!(client.get(&path), client.get(&questions))?;
                    ensure!(task.id == *id, "Formation returned another Task");
                    Records::Task(Box::new(task), questions)
                }
            };
            Ok(Loaded {
                client,
                web,
                records,
                page,
                cursor,
            })
        }));
    }

    pub fn apply(&mut self, result: Result<Loaded>) {
        match result {
            Ok(loaded) => {
                self.connection = Some(loaded.client);
                self.web = loaded.web;
                self.unavailable = None;
                if let Records::Project(_, latest) = &loaded.records {
                    self.receipt.clone_from(latest);
                    if latest.as_ref().is_some_and(watching) {
                        self.due = Some(Instant::now() + Duration::from_secs(2));
                    }
                }
                match loaded.page {
                    PageMove::First => self.back.clear(),
                    PageMove::Current => {}
                    PageMove::Previous => {
                        self.back.pop_back();
                    }
                    PageMove::Next => {
                        self.back.push_back(self.cursor.take());
                        if self.back.len() > 64 {
                            self.back.pop_front();
                        }
                    }
                }
                self.cursor = loaded.cursor;
                self.records = Some(loaded.records);
            }
            Err(error) => {
                self.unavailable = Some(error.to_string());
                if self.receipt.as_ref().is_some_and(watching) {
                    self.due = Some(Instant::now() + Duration::from_secs(5));
                }
            }
        }
    }

    pub fn attachments_enabled(&self) -> bool {
        self.connection.is_some()
            && self.unavailable.is_none()
            && match &self.records {
                Some(Records::Project(_, _)) => true,
                Some(Records::Task(task, _)) => accepts_comments(task),
                None => false,
            }
    }

    pub fn details(&self) -> String {
        let Some(target) = &self.target else {
            return String::new();
        };
        let mut details = match &self.records {
            Some(Records::Project(page, latest)) => {
                let mut text = format!("{}\n", self.reference("projects", target.id()));
                if let Some(latest) = latest {
                    text.push_str(&self.request_text(latest));
                }
                for item in &page.items {
                    if latest
                        .as_ref()
                        .is_none_or(|latest| latest.request_id != item.request_id)
                    {
                        text.push_str(&self.request_text(item));
                    }
                }
                text
            }
            Some(Records::Task(task, _)) => {
                let worker = active_worker(task).unwrap_or_default();
                format!(
                    "{} · {}\n{}\n{}\n{worker}\n",
                    task.effective_payload.title,
                    task.status,
                    self.reference("tasks", &task.id),
                    self.reference("projects", &task.project.id),
                )
            }
            None => format!("{}\n", target.id()),
        };
        if let Some(error) = &self.unavailable {
            details.push_str(&format!("Formation unavailable · {error}\n"));
        }
        details
    }

    fn request_text(&self, request: &ProjectRequest) -> String {
        let mut text = format!(
            "Request {} · {}\nManager {}\n",
            request.request_id, request.state, request.manager_id
        );
        if let Some(error) = &request.error_code {
            text.push_str(&format!("{error}\n"));
        }
        for task in &request.task_ids {
            text.push_str(&format!("{}\n", self.reference("tasks", task)));
        }
        text
    }

    fn reference(&self, resource: &str, id: &str) -> String {
        let label = if resource == "tasks" {
            "Task"
        } else {
            "Project"
        };
        match &self.web {
            Some(web) => format!("{label} {}/{resource}/{id}", web.trim_end_matches('/')),
            None => format!("{label} {id}"),
        }
    }

    pub fn summary(&self) -> Vec<String> {
        if let Some(error) = &self.unavailable {
            return vec![format!("Formation unavailable · {error}")];
        }
        match &self.records {
            Some(Records::Project(_, latest)) => vec![latest.as_ref().map_or_else(
                || "Project requests".into(),
                |request| {
                    format!(
                        "Project request {} · {} linked Tasks",
                        request.state,
                        request.task_ids.len()
                    )
                },
            )],
            Some(Records::Task(task, _)) => {
                let mut summary = vec![format!(
                    "Task {} · {}",
                    task.effective_payload.title, task.status
                )];
                if let Some(worker) = active_worker(task) {
                    summary.push(worker);
                }
                summary
            }
            None => vec![],
        }
    }
}

fn watching(receipt: &ProjectRequest) -> bool {
    matches!(
        receipt.state.as_str(),
        "queued" | "pending" | "accepted" | "running"
    )
}

fn accepts_comments(task: &Task) -> bool {
    !matches!(
        task.status.as_str(),
        "done" | "failed" | "blocked" | "cancelled"
    )
}

fn active_worker(task: &Task) -> Option<String> {
    let role = task.active_role.as_deref()?;
    let assignment = task.roles.get(role).and_then(Option::as_ref)?;
    Some(format!("Active {role} · {}", label(&assignment.agent)))
}

#[derive(Clone)]
enum Intended {
    Project,
    Comment,
    Answer(Question),
    Stop,
    Resume(String),
}

impl Intended {
    fn accepts_files(&self) -> bool {
        matches!(self, Self::Project | Self::Comment | Self::Answer(_))
    }

    fn label(&self) -> String {
        match self {
            Self::Project => "Request Project Manager".into(),
            Self::Comment => "Comment on Task".into(),
            Self::Answer(question) => format!("Answer Task question {}", question.id),
            Self::Stop => "Stop Task".into(),
            Self::Resume(_) => "Resume Task".into(),
        }
    }
}

pub struct Dialog {
    pub form: Form,
    pub details: Reader,
    target: Target,
    scope: Scope,
    choices: Vec<Intended>,
    selected: usize,
}

impl Dialog {
    fn new(managed: &Managed, scope: Scope) -> Option<Self> {
        let target = managed.target.clone()?;
        let choices = if managed.unavailable.is_some() {
            vec![]
        } else {
            match &managed.records {
                Some(Records::Project(_, _)) => vec![Intended::Project],
                Some(Records::Task(task, questions)) if accepts_comments(task) => {
                    let mut choices = vec![Intended::Comment];
                    choices.extend(questions.items.iter().cloned().map(Intended::Answer));
                    let interruption = match task.status.as_str() {
                        "paused" => task.pause.as_ref(),
                        "stopped_by_user" => task.stop.as_ref(),
                        _ => None,
                    };
                    if let Some(interruption) = interruption {
                        choices.push(Intended::Resume(interruption.entry_id.clone()));
                    }
                    if task.status != "stopped_by_user" {
                        choices.push(Intended::Stop);
                    }
                    choices
                }
                _ => vec![],
            }
        };
        let mut dialog = Self {
            form: Form::new("Formation work", [], "Close"),
            details: Reader::default(),
            choices,
            selected: 0,
            target,
            scope,
        };
        dialog.update(managed, 0);
        Some(dialog)
    }

    fn update(&mut self, managed: &Managed, attachments: usize) {
        let mut details = self
            .choices
            .get(self.selected)
            .map_or_else(String::new, |choice| match choice {
                Intended::Answer(question) => {
                    format!("Question {}\n{}\n\n", question.id, question.payload.comment)
                }
                Intended::Resume(entry) => format!("Resume interruption {entry}\n\n"),
                _ => String::new(),
            });
        if attachments > 0
            && self
                .choices
                .get(self.selected)
                .is_some_and(Intended::accepts_files)
        {
            details.push_str(&format!("Attached files · {attachments}\n"));
        }
        details.push_str(&managed.details());
        if managed.previous_available() || managed.next_available() {
            details.push_str("[ Earlier page · ] Later page\n");
        }
        self.details.set(&details, 80);
        let (fields, submit) = match self.choices.get(self.selected) {
            Some(choice) => (
                vec![
                    ("Action · ← / →".into(), choice.label()),
                    (
                        if matches!(choice, Intended::Stop | Intended::Resume(_)) {
                            "Reason"
                        } else {
                            "Message"
                        }
                        .into(),
                        String::new(),
                    ),
                ],
                "Submit",
            ),
            None => (vec![], "Close"),
        };
        self.form = Form::new("Formation work", fields, submit);
    }

    fn cycle(&mut self, delta: isize, managed: &Managed, attachments: usize) {
        if !self.choices.is_empty() {
            self.selected =
                (self.selected as isize + delta).rem_euclid(self.choices.len() as isize) as usize;
            self.update(managed, attachments);
        }
    }

    pub fn accepts_text(&self) -> bool {
        self.form.focus == 1 && self.form.fields.len() == 2
    }
}

#[derive(Clone)]
pub struct Command {
    target: Target,
    choice: Intended,
    key: Uuid,
    text: String,
    attachments: Vec<Attachment>,
}

pub enum Receipt {
    Project(ProjectRequest),
    Task(TaskReceipt),
}

impl Command {
    async fn send(&self, client: &ServiceClient) -> Result<Receipt> {
        let target = self.target.id();
        let receipt = match &self.choice {
            Intended::Project => {
                let receipt =
                    request_project(client, target, self.key, &self.text, &self.attachments)
                        .await?;
                ensure!(
                    receipt.project_id == target
                        && matches!(&self.target, Target::Project { manager, .. } if *manager == receipt.manager_id),
                    "Formation returned another Project request"
                );
                return Ok(Receipt::Project(receipt));
            }
            Intended::Comment => {
                annotate(
                    client,
                    target,
                    self.key,
                    &self.text,
                    &self.attachments,
                    None,
                )
                .await?
            }
            Intended::Answer(question) => {
                annotate(
                    client,
                    target,
                    self.key,
                    &self.text,
                    &self.attachments,
                    Some(&question.id),
                )
                .await?
            }
            Intended::Stop => change_task(client, target, self.key, &self.text, None).await?,
            Intended::Resume(entry) => {
                change_task(client, target, self.key, &self.text, Some(entry)).await?
            }
        };
        ensure!(
            receipt.task_id == target,
            "Formation returned another Task receipt"
        );
        Ok(Receipt::Task(receipt))
    }
}

impl App {
    pub(super) fn sync_managed(&mut self) {
        let target = if !self.reading {
            None
        } else if let Some(instance) = self.current()
            && instance.base_group == "project_manager"
            && let Some(id) = &instance.project_id
        {
            Some(Target::Project {
                id: id.clone(),
                manager: instance.id.clone(),
            })
        } else {
            self.coding
                .as_ref()
                .and_then(|state| state.task_id.clone())
                .map(Target::Task)
        };
        if self.managed.target != target {
            self.managed.clear();
            self.managed.target = target;
            self.managed.load(&self.formation_settings, PageMove::First);
        }
    }

    pub(super) fn open_managed(&mut self, expected: Option<&Target>) {
        if self.write.is_some() && self.managed.dialog.is_none() {
            return;
        }
        if expected.is_some_and(|target| self.managed.target.as_ref() != Some(target)) {
            return;
        }
        let Some(scope) = self.scope() else { return };
        self.composing = false;
        let pending = self.pending_managed.get(&scope);
        let attachments = self.draft().map_or(0, |draft| draft.attachments.len());
        let mut dialog = Dialog::new(&self.managed, scope);
        if let Some(dialog) = &mut dialog {
            if let Some(command) = pending {
                dialog.form = Form::new("Formation response unavailable", [], "Retry");
                dialog.details.set(
                    &format!(
                        "{}\n{}\n{}",
                        command.choice.label(),
                        command.target.id(),
                        command.text
                    ),
                    80,
                );
            } else {
                dialog.update(&self.managed, attachments);
            }
        }
        self.managed.dialog = dialog;
    }

    pub(super) fn managed_key(&mut self, key: crossterm::event::KeyEvent) {
        use crossterm::event::KeyCode;
        let pending = self
            .scope()
            .is_some_and(|scope| self.pending_managed.contains_key(&scope));
        let attachments = self.draft().map_or(0, |draft| draft.attachments.len());
        let Some(mut dialog) = self.managed.dialog.take() else {
            return;
        };
        let action = match key.code {
            KeyCode::Esc => return,
            KeyCode::Enter if pending => Some(FormAction::Submit),
            KeyCode::PageUp => {
                dialog.details.scroll(-5, 5);
                None
            }
            KeyCode::PageDown => {
                dialog.details.scroll(5, 5);
                None
            }
            KeyCode::Char('[' | ']')
                if !dialog.accepts_text()
                    && !pending
                    && dialog
                        .form
                        .fields
                        .get(1)
                        .is_none_or(|f| f.1.text().is_empty()) =>
            {
                let page = if key.code == KeyCode::Char('[') {
                    PageMove::Previous
                } else {
                    PageMove::Next
                };
                self.managed.load(&self.formation_settings, page);
                None
            }
            KeyCode::Left | KeyCode::Up if dialog.form.focus == 0 && !pending => {
                dialog.cycle(-1, &self.managed, attachments);
                None
            }
            KeyCode::Right | KeyCode::Down if dialog.form.focus == 0 && !pending => {
                dialog.cycle(1, &self.managed, attachments);
                None
            }
            KeyCode::Tab | KeyCode::BackTab | KeyCode::Enter => dialog.form.key(key),
            _ if dialog.accepts_text() && !pending => dialog.form.key(key),
            _ => None,
        };
        self.managed.dialog = Some(dialog);
        if let Some(action) = action {
            self.managed_form_action(action, 0, 0);
        }
    }

    pub(super) fn managed_form_action(&mut self, action: FormAction, column: usize, width: usize) {
        let attachments = self
            .draft()
            .map_or_else(Vec::new, |draft| draft.attachments.clone());
        let Some(scope) = self.scope() else { return };
        let Some(mut dialog) = self.managed.dialog.take() else {
            return;
        };
        let existing = self.pending_managed.get(&scope).cloned();
        match action {
            FormAction::Cancel => return,
            FormAction::Focus(0) if existing.is_none() => {
                dialog.cycle(1, &self.managed, attachments.len())
            }
            FormAction::Focus(index) => dialog.form.click(index, column, width),
            FormAction::Submit => {
                if self.write.is_some() {
                    self.managed.dialog = Some(dialog);
                    return;
                }
                let command = match existing {
                    Some(command) => command,
                    None => {
                        let Some(choice) = dialog.choices.get(dialog.selected).cloned() else {
                            return;
                        };
                        let text = dialog.form.fields[1].1.text().to_owned();
                        let attachments = if choice.accepts_files() {
                            attachments
                        } else {
                            vec![]
                        };
                        if text.trim().is_empty() && attachments.is_empty() {
                            self.error = Some("Enter a message or reason".into());
                            self.managed.dialog = Some(dialog);
                            return;
                        }
                        Command {
                            target: dialog.target.clone(),
                            choice,
                            key: Uuid::new_v4(),
                            text,
                            attachments,
                        }
                    }
                };
                if dialog.scope == scope
                    && self.managed.target.as_ref() == Some(&command.target)
                    && let Some(client) = self.managed.connection.clone()
                {
                    self.pending_managed.insert(scope.clone(), command.clone());
                    self.error = None;
                    self.control_status = None;
                    self.write = Some(tokio::spawn(async move {
                        WriteReply::Managed(scope, command.send(&client).await)
                    }));
                }
            }
        }
        self.managed.dialog = Some(dialog);
    }

    pub(super) fn managed_reply(&mut self, scope: Scope, result: Result<Receipt>) {
        let accepted = result.is_ok();
        let uploaded = self
            .pending_managed
            .get(&scope)
            .is_some_and(|command| !command.attachments.is_empty());
        if accepted || result.as_ref().err().is_some_and(rejection) {
            self.pending_managed.remove(&scope);
        }
        if accepted
            && uploaded
            && let Some(draft) = self.drafts.get_mut(&scope)
        {
            draft.attachments.clear();
        }
        if !self.reading || self.scope().as_ref() != Some(&scope) {
            return;
        }
        match result {
            Ok(Receipt::Project(request)) => {
                self.managed.notice = Some(format!(
                    "Project request {} · {}",
                    request.request_id, request.state
                ));
                self.managed.receipt = Some(request);
            }
            Ok(Receipt::Task(receipt)) => {
                self.managed.notice = Some(format!(
                    "Task entry {} · {}",
                    receipt.entry_id, receipt.status
                ));
            }
            Err(error) => {
                self.error = Some(if rejection(&error) {
                    error.to_string()
                } else {
                    format!("Formation response unavailable · Enter retries this write · {error}")
                });
                if rejection(&error) {
                    self.managed
                        .load(&self.formation_settings, PageMove::Current);
                }
                return;
            }
        }
        self.managed.dialog = None;
        self.live.refresh_history = true;
        self.managed.load(&self.formation_settings, PageMove::First);
    }

    pub(super) fn managed_loaded(&mut self, result: Result<Loaded>) {
        let page = result.as_ref().ok().map(|loaded| loaded.page);
        self.managed.apply(result);
        if matches!(page, Some(PageMove::Previous | PageMove::Next))
            && self.managed.dialog.is_some()
        {
            self.open_managed(None);
        }
    }
}
