//! Input and rendering remain local while reads run in cancellable jobs.

use crate::model::{LaneCode, Project, Task};
use crate::{analytics, board, config, projects, task_history, view};
use anyhow::{Result, bail};
use crossterm::event::{KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use ratatui::layout::Rect;
use std::{
    collections::BTreeMap,
    path::PathBuf,
    time::{Duration, Instant},
};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    Arguments,
    api::{ApiFailure, Meta, ServiceClient},
    form::{Form, FormAction},
    profile::{self, ConnectionSettings, Service},
    reader::Reader,
    shell::{HitTarget, Pointer},
    theme::{ColorDepth, Palette},
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Section {
    Board,
    Projects,
    Reports,
    Commander,
    Config,
    Connection,
}
impl Section {
    pub const ALL: [Self; 6] = [
        Self::Board,
        Self::Projects,
        Self::Reports,
        Self::Commander,
        Self::Config,
        Self::Connection,
    ];
    pub const LABELS: [&'static str; 6] = [
        "Board",
        "Projects",
        "Reports",
        "Commander",
        "Config",
        "Connection",
    ];
    pub fn index(self) -> usize {
        Self::ALL.iter().position(|value| *value == self).unwrap()
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Menu,
    Navigate(Section),
    Lane(LaneCode),
    Task(String),
    Project(String),
    ProjectBoard(String),
    AllProjects,
    Open,
    Back,
    Next,
    Previous,
    Refresh,
    Filter,
    Connection,
    SaveConnection,
    Help,
    Quit,
    Actions,
    FocusList,
    FocusDetail,
    TaskHistory,
    TaskPayload,
    TaskRevision,
    TaskCurrent,
    HistoryNext,
    HistoryPrevious,
    EntryNext,
    EntryPrevious,
    Entry(String),
    TaskLinks,
    TaskLink(usize),
    EntryReference(String),
    EvaluationReference(String),
    LinkedTask(String),
    ChartOpen(String, u64),
    ConfigEdit,
    ConfigReview,
    ConfigApply,
    ConfigDiscard,
    ConfigBack,
    Edit(FormAction),
}
pub enum Detail {
    Task(Box<Task>),
    Project(Box<Project>),
}
pub enum Io {
    Connected(u64, Box<Result<(ServiceClient, Meta)>>),
    Detail(u64, u64, String, Box<Result<Detail>>),
}
#[derive(Clone, Copy)]
pub enum FormKind {
    Connection,
    BoardFilter,
    ProjectFilter,
    TaskRevision,
    ReportFilter,
    ConfigValue,
    ConfigDeparture,
}
pub const BOARD_FILTERS: [(&str, &str); 9] = [
    ("project_id", "Project ID (empty: all projects)"),
    ("participant_id", "Participant agent ID"),
    ("role", "Role (creator/assignee/tester/fixer)"),
    ("node_id", "Assignment node ID"),
    ("status", "Exact status code"),
    ("updated_from", "Updated from (UTC, inclusive)"),
    ("updated_until", "Updated until (UTC, exclusive)"),
    ("done_from", "Done from (UTC, inclusive)"),
    ("done_until", "Done until (UTC, exclusive)"),
];
pub struct App {
    pub settings: ConnectionSettings,
    pub profile_name: String,
    pub profile_path: PathBuf,
    pub client: Option<ServiceClient>,
    pub meta: Option<Meta>,
    pub section: Section,
    pub board: board::State,
    pub projects: projects::State,
    pub analytics: analytics::State,
    pub analytics_area: Rect,
    pub configuration: config::State,
    pub task_history: task_history::State,
    pub task_revision: Option<u64>,
    pub task_links: Option<(Vec<(String, Action)>, usize)>,
    pub history_area: Rect,
    pub detail: Option<Detail>,
    pub detail_id: Option<String>,
    pub reader: Reader,
    pub detail_focus: bool,
    pub form: Option<Form>,
    pub form_kind: FormKind,
    pub navigation: bool,
    pub nav_selected: usize,
    pub help: bool,
    pub palette: Option<usize>,
    pub keyboard_focus: Option<Action>,
    pub hits: Vec<HitTarget<Action>>,
    pub pointer: Pointer<Action>,
    pub list_areas: Vec<(LaneCode, Rect)>,
    pub projects_area: Rect,
    pub detail_area: Rect,
    pub error: Option<String>,
    pub status: String,
    pub loading: bool,
    pub dirty: bool,
    pub quit: bool,
    epoch: u64,
    detail_generation: u64,
    requested_revision: Option<u64>,
    task_back: Vec<task_ui::Bookmark>,
    analytics_return: Option<analytics::Kind>,
    after_config: Option<Action>,
    suspended_form: Option<(FormKind, Form)>,
    connection_job: Option<JoinHandle<()>>,
    detail_job: Option<JoinHandle<()>>,
    retry_at: Option<Instant>,
    retry_delay: Duration,
    io_sender: mpsc::Sender<Io>,
    board_sender: mpsc::Sender<board::Reply>,
    project_sender: mpsc::Sender<projects::Reply>,
    task_sender: mpsc::Sender<task_history::Reply>,
    analytics_sender: mpsc::Sender<analytics::Reply>,
    config_sender: mpsc::Sender<config::Reply>,
}
impl App {
    pub fn new(
        arguments: Arguments,
        io_sender: mpsc::Sender<Io>,
        board_sender: mpsc::Sender<board::Reply>,
        project_sender: mpsc::Sender<projects::Reply>,
        task_sender: mpsc::Sender<task_history::Reply>,
        analytics_sender: mpsc::Sender<analytics::Reply>,
        config_sender: mpsc::Sender<config::Reply>,
    ) -> Result<Self> {
        let profile_path = arguments
            .config
            .map(Ok)
            .unwrap_or_else(profile::default_path)?;
        let mut settings = profile::load(&profile_path, &arguments.profile, Service::Formation)?;
        settings.url = profile::resolve_endpoint(
            arguments.url.as_deref(),
            std::env::var(Service::Formation.environment_key())
                .ok()
                .as_deref(),
            settings.url.as_deref(),
        );
        if arguments.ca_file.is_some() {
            settings.ca_file = arguments.ca_file;
        }
        if arguments.no_mouse {
            settings.mouse = false;
        }
        let mut app = Self {
            settings,
            profile_name: arguments.profile,
            profile_path,
            client: None,
            meta: None,
            section: Section::Board,
            board: Default::default(),
            projects: Default::default(),
            analytics: Default::default(),
            analytics_area: Rect::default(),
            configuration: Default::default(),
            task_history: Default::default(),
            task_revision: None,
            task_links: None,
            history_area: Rect::default(),
            detail: None,
            detail_id: None,
            reader: Reader::default(),
            detail_focus: false,
            form: None,
            form_kind: FormKind::Connection,
            navigation: false,
            nav_selected: 0,
            help: false,
            palette: None,
            keyboard_focus: None,
            hits: vec![],
            pointer: Default::default(),
            list_areas: vec![],
            projects_area: Rect::default(),
            detail_area: Rect::default(),
            error: None,
            status: "Connecting…".into(),
            loading: false,
            dirty: true,
            quit: false,
            epoch: 0,
            detail_generation: 0,
            requested_revision: None,
            task_back: vec![],
            analytics_return: None,
            after_config: None,
            suspended_form: None,
            connection_job: None,
            detail_job: None,
            retry_at: None,
            retry_delay: Duration::from_secs(1),
            io_sender,
            board_sender,
            project_sender,
            task_sender,
            analytics_sender,
            config_sender,
        };
        app.connect(false);
        Ok(app)
    }
    fn connect(&mut self, retry: bool) {
        if !retry && let Err(error) = self.configuration.reset() {
            self.error = Some(format!("{error:#}"));
            self.dirty = true;
            return;
        }
        self.configuration.cancel_read();
        self.epoch = self.epoch.wrapping_add(1);
        if let Some(job) = self.connection_job.take() {
            job.abort();
        }
        self.board.cancel();
        self.projects.cancel();
        self.analytics.cancel();
        self.cancel_detail();
        self.task_history.cancel();
        self.client = None;
        self.retry_at = None;
        self.error = None;
        if !retry {
            self.reset_task();
            self.analytics.reset();
            self.analytics_return = None;
            self.meta = None;
            self.board.set_filters(BTreeMap::new());
            self.projects.filter(String::new());
            self.detail = None;
            self.detail_id = None;
        }
        let Some(url) = &self.settings.url else {
            self.status = "Set a Formation endpoint".into();
            self.open_connection();
            return;
        };
        let client =
            match ServiceClient::new(url, Service::Formation, self.settings.ca_file.as_deref()) {
                Ok(client) => client,
                Err(error) => {
                    self.error = Some(format!("{error:#}"));
                    self.open_connection();
                    return;
                }
            };
        self.loading = true;
        self.status = "Connecting…".into();
        let epoch = self.epoch;
        let sender = self.io_sender.clone();
        self.connection_job = Some(tokio::spawn(async move {
            let result = client.connect().await.map(|meta| (client, meta));
            let _ = sender.send(Io::Connected(epoch, Box::new(result))).await;
        }));
        self.dirty = true;
    }
    fn cancel_detail(&mut self) {
        self.detail_generation = self.detail_generation.wrapping_add(1);
        if let Some(job) = self.detail_job.take() {
            job.abort();
        }
    }
    fn read_detail(&mut self, id: String, task: bool) {
        self.read_detail_at(id, task, None);
    }
    fn read_detail_at(&mut self, id: String, task: bool, revision: Option<u64>) {
        let Some(client) = self.client.clone() else {
            return;
        };
        self.cancel_detail();
        if self.detail_id.as_ref() != Some(&id) {
            self.task_history.reset();
            self.task_revision = None;
            self.task_links = None;
            self.detail = None;
            self.reader = Reader::default();
        }
        if task {
            if let Some((lane, index)) = self.board.pages.iter().find_map(|(lane, page)| {
                page.items
                    .iter()
                    .position(|row| row.id == id)
                    .map(|index| (*lane, index))
            }) {
                self.board.select(lane, index);
            }
        } else if let Some(index) = self
            .projects
            .page
            .as_ref()
            .and_then(|page| page.items.iter().position(|row| row.id == id))
        {
            self.projects.selected = index;
        }
        self.detail_id = Some(id.clone());
        self.requested_revision = revision;
        self.detail_focus = true;
        let epoch = self.epoch;
        let generation = self.detail_generation;
        let sender = self.io_sender.clone();
        self.detail_job = Some(tokio::spawn(async move {
            let mut path = format!("{}/{id}", if task { "tasks" } else { "projects" });
            if let Some(sequence) = revision {
                path.push_str(&format!("?sequence={sequence}"));
            }
            let result = if task {
                client
                    .get::<Task>(&path)
                    .await
                    .map(|value| Detail::Task(Box::new(value)))
            } else {
                client
                    .get::<Project>(&path)
                    .await
                    .map(|value| Detail::Project(Box::new(value)))
            };
            let _ = sender
                .send(Io::Detail(epoch, generation, id, Box::new(result)))
                .await;
        }));
    }
    pub fn io_reply(&mut self, reply: Io) {
        match reply {
            Io::Connected(epoch, result) if epoch == self.epoch => {
                self.loading = false;
                self.connection_job = None;
                match *result {
                    Ok((client, meta)) => {
                        self.client = Some(client);
                        self.meta = Some(meta);
                        self.error = None;
                        self.status = "Connected · ? Help".into();
                        self.retry_delay = Duration::from_secs(1);
                        self.refresh();
                    }
                    Err(error) => {
                        if retryable(&error) {
                            self.retry_later();
                        } else if self.meta.is_none() {
                            self.section = Section::Connection;
                            self.detail_focus = true;
                        }
                        self.error = Some(format!("{error:#}"));
                    }
                }
            }
            Io::Detail(epoch, generation, id, result)
                if epoch == self.epoch
                    && generation == self.detail_generation
                    && self.detail_id.as_ref() == Some(&id) =>
            {
                self.detail_job = None;
                match *result {
                    Ok(detail) => {
                        let actual = match &detail {
                            Detail::Task(task) => &task.id,
                            Detail::Project(project) => &project.id,
                        };
                        if *actual == id {
                            if let Detail::Task(task) = detail {
                                if let Err(error) = self.install_task(task) {
                                    self.error = Some(format!("{error:#}"));
                                }
                            } else {
                                self.detail = Some(detail);
                            }
                        } else {
                            self.error = Some("The service returned a different detail ID".into());
                        }
                    }
                    Err(error) => self.error = Some(format!("{error:#}")),
                }
            }
            _ => return,
        }
        self.pointer.clear();
        self.dirty = true;
    }
    pub fn retry_later(&mut self) {
        if self.retry_at.is_none() {
            self.retry_at = Some(Instant::now() + self.retry_delay);
            self.retry_delay = (self.retry_delay * 2).min(Duration::from_secs(30));
        }
    }
    fn refresh(&mut self) {
        if let Some(client) = self.client.clone() {
            if let Some(id) = self.detail_id.clone() {
                if matches!(self.detail, Some(Detail::Task(_))) && self.task_history.history_mode {
                    self.task_history.refresh(client, self.task_sender.clone());
                } else {
                    self.read_detail_at(id, self.section == Section::Board, self.task_revision);
                }
            } else {
                match self.section {
                    Section::Board => self.board.fresh(client, self.board_sender.clone()),
                    Section::Projects => self.projects.fresh(client, self.project_sender.clone()),
                    Section::Reports => self.analytics.load(
                        analytics::Kind::Reports,
                        client,
                        self.analytics_sender.clone(),
                        false,
                    ),
                    Section::Commander => self.analytics.load(
                        analytics::Kind::Commander,
                        client,
                        self.analytics_sender.clone(),
                        false,
                    ),
                    Section::Config => {
                        if let Some(meta) = &self.meta
                            && let Err(error) = self.configuration.load(
                                client,
                                &meta.deployment.id,
                                self.config_sender.clone(),
                            )
                        {
                            self.error = Some(format!("{error:#}"));
                        }
                    }
                    Section::Connection => {}
                }
            }
        } else {
            self.connect(true);
        }
    }
    fn open_connection(&mut self) {
        self.form_kind = FormKind::Connection;
        self.form = Some(Form::new(
            "Formation connection",
            [
                (
                    "HTTPS API base".into(),
                    self.settings.url.clone().unwrap_or_default(),
                ),
                (
                    "Cluster CA file (empty: host trust)".into(),
                    self.settings
                        .ca_file
                        .as_ref()
                        .map(|path| path.display().to_string())
                        .unwrap_or_default(),
                ),
                ("Local profile".into(), self.profile_name.clone()),
                ("Theme".into(), self.settings.theme.clone()),
                ("Mouse (true/false)".into(), self.settings.mouse.to_string()),
                (
                    "Motion (true/false)".into(),
                    self.settings.motion.to_string(),
                ),
            ],
            "Connect",
        ));
    }
    fn submit_form(&mut self) -> Result<()> {
        let Some(form) = self.form.take() else {
            return Ok(());
        };
        let values = form.values();
        let result = (|| -> Result<()> {
            match self.form_kind {
                FormKind::Connection => {
                    if values[2].trim().is_empty() {
                        bail!("Enter a local profile name");
                    }
                    Palette::new(&values[3], ColorDepth::detect())?;
                    let settings = ConnectionSettings {
                        url: Some(values[0].trim().into()),
                        ca_file: (!values[1].trim().is_empty())
                            .then(|| PathBuf::from(values[1].trim())),
                        theme: values[3].clone(),
                        mouse: values[4].parse()?,
                        motion: values[5].parse()?,
                    };
                    ServiceClient::new(
                        settings.url.as_deref().unwrap(),
                        Service::Formation,
                        settings.ca_file.as_deref(),
                    )?;
                    self.settings = settings;
                    self.profile_name = values[2].trim().into();
                    self.connect(false);
                }
                FormKind::BoardFilter => {
                    let filters = BOARD_FILTERS
                        .iter()
                        .zip(values)
                        .filter(|(_, value)| !value.trim().is_empty())
                        .map(|((key, _), value)| ((*key).into(), value.trim().into()))
                        .collect();
                    self.board.set_filters(filters);
                    self.action(Action::Navigate(Section::Board));
                }
                FormKind::ProjectFilter => {
                    self.projects.filter(values[0].trim().into());
                    self.action(Action::Navigate(Section::Projects));
                }
                FormKind::TaskRevision => self.submit_task_revision(&values)?,
                FormKind::ReportFilter => self.submit_report_filters(values)?,
                FormKind::ConfigValue => self.configuration.edit(&values[0])?,
                FormKind::ConfigDeparture => {
                    self.configuration.discard()?;
                    self.suspended_form = None;
                    if let Some(action) = self.after_config.take() {
                        self.action(action);
                    }
                }
            }
            Ok(())
        })();
        if result.is_err() {
            self.form = Some(form);
        }
        result
    }
    pub fn action(&mut self, action: Action) {
        self.keyboard_focus = None;
        let result = (|| -> Result<()> {
            if self.guard_config_departure(&action)? {
                return Ok(());
            }
            if self.section == Section::Config
                && matches!(
                    action,
                    Action::ConfigEdit
                        | Action::ConfigReview
                        | Action::ConfigApply
                        | Action::ConfigDiscard
                        | Action::ConfigBack
                        | Action::Edit(FormAction::Submit)
                )
            {
                self.error = None;
            }
            match action {
                Action::Menu => {
                    self.navigation = !self.navigation;
                    self.nav_selected = self.section.index();
                }
                Action::Navigate(section) => {
                    self.error = None;
                    self.analytics.cancel();
                    self.configuration.cancel_read();
                    self.analytics_return = None;
                    self.reset_task();
                    self.section = section;
                    let kind = match section {
                        Section::Reports => Some(analytics::Kind::Reports),
                        Section::Commander => Some(analytics::Kind::Commander),
                        _ => None,
                    };
                    if let Some(kind) = kind
                        && self.analytics.kind != kind
                    {
                        self.analytics.kind = kind;
                        self.analytics.selected = None;
                        self.analytics.version = self.analytics.version.wrapping_add(1);
                    }
                    self.navigation = false;
                    self.palette = None;
                    self.cancel_detail();
                    self.detail = None;
                    self.detail_id = None;
                    self.detail_focus = matches!(section, Section::Connection | Section::Config);
                    self.reader = Reader::default();
                    self.refresh();
                }
                Action::Lane(lane) => {
                    self.board.select_lane(lane);
                    self.detail_focus = false;
                }
                Action::Task(id) => {
                    self.task_back.clear();
                    self.task_history.history_mode = false;
                    self.read_detail(id, true);
                }
                Action::Project(id) => self.read_detail(id, false),
                Action::ProjectBoard(id) => {
                    let mut filters = self.board.filters.clone();
                    filters.insert("project_id".into(), id);
                    self.board.set_filters(filters);
                    self.action(Action::Navigate(Section::Board));
                }
                Action::AllProjects => {
                    let mut filters = self.board.filters.clone();
                    filters.remove("project_id");
                    self.board.set_filters(filters);
                    self.action(Action::Navigate(Section::Board));
                }
                Action::Open => {
                    if self.section == Section::Board {
                        if let Some(id) = self.board.selected_id.clone() {
                            self.read_detail(id, true);
                        }
                    } else if self.section == Section::Projects
                        && let Some(project) = self.projects.current()
                    {
                        self.read_detail(project.id.clone(), false);
                    } else if matches!(self.section, Section::Reports | Section::Commander)
                        && let Some(key) = self.analytics.selected.clone()
                    {
                        self.open_chart(&key, self.analytics.version)?;
                    }
                }
                Action::Back => {
                    if self.form.is_some() && matches!(self.form_kind, FormKind::ConfigDeparture) {
                        self.form = None;
                        self.after_config = None;
                        if let Some((kind, form)) = self.suspended_form.take() {
                            self.form_kind = kind;
                            self.form = Some(form);
                        }
                    } else if self.form.is_some() {
                        self.form = None;
                    } else if self.help {
                        self.help = false;
                    } else if self.palette.is_some() {
                        self.palette = None;
                    } else if self.navigation {
                        self.navigation = false;
                    } else if self.section == Section::Config {
                        self.configuration.review = None;
                        self.detail_focus = true;
                    } else if self.task_links.is_some() {
                        self.task_links = None;
                    } else if !self.task_history.references.is_empty() {
                        self.task_history.references.pop();
                        self.task_history.cancel_reference();
                    } else if !self.task_back.is_empty() {
                        self.restore_task();
                    } else if self.detail_id.is_none()
                        && let Some(kind) = self.analytics_return.take()
                    {
                        self.board.cancel();
                        self.section = if kind == analytics::Kind::Reports {
                            Section::Reports
                        } else {
                            Section::Commander
                        };
                        self.nav_selected = self.section.index();
                        self.detail_focus = false;
                    } else {
                        self.reset_task();
                        self.cancel_detail();
                        self.detail = None;
                        self.detail_id = None;
                        self.detail_focus = false;
                    }
                }
                Action::Next => {
                    if let Some(client) = self.client.clone() {
                        match self.section {
                            Section::Board => self.board.next(client, self.board_sender.clone()),
                            Section::Projects => {
                                self.projects.next(client, self.project_sender.clone())
                            }
                            _ => {}
                        }
                    }
                }
                Action::Previous => {
                    if let Some(client) = self.client.clone() {
                        match self.section {
                            Section::Board => {
                                self.board.previous(client, self.board_sender.clone())
                            }
                            Section::Projects => {
                                self.projects.previous(client, self.project_sender.clone())
                            }
                            _ => {}
                        }
                    }
                }
                Action::Refresh => {
                    self.error = None;
                    if matches!(self.section, Section::Reports | Section::Commander) {
                        if let Some(client) = self.client.clone() {
                            self.analytics.load(
                                self.analytics.kind,
                                client,
                                self.analytics_sender.clone(),
                                true,
                            );
                        } else {
                            self.connect(true);
                        }
                    } else {
                        if self.section == Section::Board && self.detail_id.is_none() {
                            self.board.filters.remove("snapshot");
                        }
                        self.refresh();
                    }
                }
                Action::Filter => {
                    if self.section == Section::Board {
                        self.form_kind = FormKind::BoardFilter;
                        self.form = Some(Form::new(
                            "Board filters",
                            BOARD_FILTERS.map(|(key, label)| {
                                (
                                    label.into(),
                                    self.board.filters.get(key).cloned().unwrap_or_default(),
                                )
                            }),
                            "Apply",
                        ));
                    } else if self.section == Section::Projects {
                        self.form_kind = FormKind::ProjectFilter;
                        self.form = Some(Form::new(
                            "Project search",
                            [("Project name".into(), self.projects.query.clone())],
                            "Search",
                        ));
                    } else if self.section == Section::Reports {
                        self.open_report_filters();
                    }
                }
                Action::Connection => self.open_connection(),
                Action::SaveConnection => {
                    profile::save(
                        &self.profile_path,
                        &self.profile_name,
                        Service::Formation,
                        &self.settings,
                    )?;
                    self.status = "Formation profile saved".into();
                }
                Action::Help => self.help = !self.help,
                Action::Quit => self.quit = true,
                Action::Actions => self.palette = Some(0),
                Action::FocusList => self.detail_focus = false,
                Action::FocusDetail => self.detail_focus = true,
                Action::ChartOpen(key, version) => self.open_chart(&key, version)?,
                Action::ConfigEdit => self.open_config_edit()?,
                Action::ConfigReview => {
                    let client = self
                        .client
                        .clone()
                        .ok_or_else(|| anyhow::anyhow!("Connect to Formation first"))?;
                    self.configuration.review(client)?;
                }
                Action::ConfigApply => self.configuration.apply(self.config_sender.clone())?,
                Action::ConfigDiscard => self.configuration.discard()?,
                Action::ConfigBack => self.configuration.review = None,
                action @ (Action::TaskHistory
                | Action::TaskPayload
                | Action::TaskRevision
                | Action::TaskCurrent
                | Action::HistoryNext
                | Action::HistoryPrevious
                | Action::EntryNext
                | Action::EntryPrevious
                | Action::Entry(_)
                | Action::TaskLinks
                | Action::TaskLink(_)
                | Action::EntryReference(_)
                | Action::EvaluationReference(_)
                | Action::LinkedTask(_)) => self.task_action(action)?,
                Action::Edit(FormAction::Submit) => self.submit_form()?,
                Action::Edit(FormAction::Cancel) => self.action(Action::Back),
                Action::Edit(FormAction::Focus(index)) => {
                    if let Some(form) = &mut self.form {
                        form.focus = index;
                    }
                }
            }
            Ok(())
        })();
        if let Err(error) = result {
            self.error = Some(format!("{error:#}"));
        }
        self.pointer.clear();
        self.dirty = true;
    }
    pub fn move_selection(&mut self, delta: isize) {
        self.keyboard_focus = None;
        if self.detail_focus
            && (self.detail_id.is_some()
                || matches!(self.section, Section::Connection | Section::Config))
        {
            if self.task_history.history_mode && matches!(self.detail, Some(Detail::Task(_))) {
                self.task_scroll(delta);
            } else {
                self.reader
                    .scroll(delta, self.detail_area.height.saturating_sub(2).into());
            }
        } else if self.section == Section::Board {
            if let Some(page) = self.board.pages.get(&self.board.lane) {
                let index = page
                    .items
                    .iter()
                    .position(|row| Some(&row.id) == self.board.selected_id.as_ref())
                    .unwrap_or(0);
                let index = index
                    .saturating_add_signed(delta)
                    .min(page.items.len().saturating_sub(1));
                self.board.select(self.board.lane, index);
            }
        } else if self.section == Section::Projects {
            self.projects.move_selection(delta);
        } else if matches!(self.section, Section::Reports | Section::Commander) {
            self.analytics.move_selection(delta);
        }
        self.dirty = true;
    }
    fn focus_control(&mut self, back: bool) {
        let controls = self
            .hits
            .iter()
            .map(|hit| hit.action.clone())
            .collect::<Vec<_>>();
        if controls.is_empty() {
            return;
        }
        let current = self
            .keyboard_focus
            .as_ref()
            .and_then(|action| controls.iter().position(|value| value == action));
        let next = match (current, back) {
            (Some(0), true) | (None, true) => controls.len() - 1,
            (Some(index), true) => index - 1,
            (Some(index), false) => (index + 1) % controls.len(),
            (None, false) => 0,
        };
        self.keyboard_focus = Some(controls[next].clone());
        self.dirty = true;
    }
    pub fn key(&mut self, key: KeyEvent) {
        if key.kind == KeyEventKind::Release {
            return;
        }
        if key.code == KeyCode::Char('c') && key.modifiers.contains(KeyModifiers::CONTROL) {
            self.action(Action::Quit);
            return;
        }
        if let Some(form) = &mut self.form {
            if let Some(action) = form.key(key) {
                self.action(Action::Edit(action));
            }
            self.dirty = true;
            return;
        }
        if self.help {
            if matches!(key.code, KeyCode::Esc | KeyCode::Char('?')) {
                self.action(Action::Back);
            }
            return;
        }
        if self.task_links.is_some() {
            self.task_links_key(key);
            return;
        }
        if let Some(index) = self.palette {
            match key.code {
                KeyCode::Up | KeyCode::Char('k') => self.palette = Some(index.saturating_sub(1)),
                KeyCode::Down | KeyCode::Char('j') => {
                    self.palette = Some((index + 1).min(view::commands().len() - 1))
                }
                KeyCode::Enter => self.action(view::commands()[index].1.clone()),
                KeyCode::Esc => self.action(Action::Back),
                _ => {}
            }
            self.dirty = true;
            return;
        }
        if self.navigation {
            match key.code {
                KeyCode::Up | KeyCode::Char('k') => {
                    self.nav_selected = self.nav_selected.saturating_sub(1)
                }
                KeyCode::Down | KeyCode::Char('j') | KeyCode::Tab => {
                    self.nav_selected = (self.nav_selected + 1) % Section::ALL.len()
                }
                KeyCode::Enter => self.action(Action::Navigate(Section::ALL[self.nav_selected])),
                KeyCode::Esc => self.action(Action::Back),
                _ => {}
            }
            self.dirty = true;
            return;
        }
        match key.code {
            KeyCode::Tab | KeyCode::BackTab => self.focus_control(key.code == KeyCode::BackTab),
            KeyCode::Enter => self.action(self.keyboard_focus.clone().unwrap_or(Action::Open)),
            KeyCode::Esc => self.action(Action::Back),
            KeyCode::Up | KeyCode::Char('k') => self.move_selection(-1),
            KeyCode::Down | KeyCode::Char('j') => self.move_selection(1),
            KeyCode::Left | KeyCode::Right => {
                if self.detail_id.is_some() {
                    self.detail_focus = key.code == KeyCode::Right;
                    self.dirty = true;
                } else if self.section == Section::Board {
                    let index = LaneCode::ALL
                        .iter()
                        .position(|lane| *lane == self.board.lane)
                        .unwrap();
                    let next = if key.code == KeyCode::Left {
                        index.saturating_sub(1)
                    } else {
                        (index + 1).min(5)
                    };
                    self.action(Action::Lane(LaneCode::ALL[next]));
                }
            }
            KeyCode::PageDown | KeyCode::PageUp
                if self.detail_focus
                    && self.task_history.history_mode
                    && self.task_history.references.is_empty() =>
            {
                self.action(if key.code == KeyCode::PageDown {
                    Action::HistoryNext
                } else {
                    Action::HistoryPrevious
                });
            }
            KeyCode::PageDown | KeyCode::PageUp if self.detail_focus => {
                let height = self.detail_area.height.saturating_sub(2) as isize;
                self.move_selection(if key.code == KeyCode::PageDown {
                    height
                } else {
                    -height
                });
            }
            KeyCode::PageDown | KeyCode::PageUp
                if matches!(self.section, Section::Reports | Section::Commander) =>
            {
                let delta = self.analytics_area.height.saturating_sub(1).max(1) as isize;
                self.move_selection(if key.code == KeyCode::PageDown {
                    delta
                } else {
                    -delta
                });
            }
            KeyCode::PageDown => self.action(Action::Next),
            KeyCode::PageUp => self.action(Action::Previous),
            KeyCode::Home | KeyCode::End => {
                if self.detail_focus {
                    if self.task_history.history_mode
                        && matches!(self.detail, Some(Detail::Task(_)))
                    {
                        self.task_reader_edge(key.code == KeyCode::End);
                        self.dirty = true;
                        return;
                    }
                    if key.code == KeyCode::Home {
                        self.reader.start();
                    } else {
                        self.reader
                            .end(self.detail_area.height.saturating_sub(2).into());
                    }
                } else if self.section == Section::Board {
                    let index = if key.code == KeyCode::Home {
                        0
                    } else {
                        self.board
                            .pages
                            .get(&self.board.lane)
                            .map_or(0, |page| page.items.len().saturating_sub(1))
                    };
                    self.board.select(self.board.lane, index);
                } else if matches!(self.section, Section::Reports | Section::Commander) {
                    self.analytics.move_selection(if key.code == KeyCode::Home {
                        -isize::MAX
                    } else {
                        isize::MAX
                    });
                } else {
                    self.projects.selected = if key.code == KeyCode::Home {
                        0
                    } else {
                        self.projects
                            .page
                            .as_ref()
                            .map_or(0, |page| page.items.len().saturating_sub(1))
                    };
                }
                self.dirty = true;
            }
            KeyCode::Char('r') => self.action(Action::Refresh),
            KeyCode::Char('e') if self.section == Section::Config => {
                self.action(Action::ConfigEdit)
            }
            KeyCode::Char('v') if self.section == Section::Config => {
                self.action(Action::ConfigReview)
            }
            KeyCode::Char('a') if self.section == Section::Config => {
                self.action(Action::ConfigApply)
            }
            KeyCode::Char('h') if matches!(self.detail, Some(Detail::Task(_))) => {
                self.action(Action::TaskHistory)
            }
            KeyCode::Char('b') if matches!(self.detail, Some(Detail::Task(_))) => {
                self.action(Action::TaskPayload)
            }
            KeyCode::Char('v') if matches!(self.detail, Some(Detail::Task(_))) => {
                self.action(Action::TaskRevision)
            }
            KeyCode::Char('c') if matches!(self.detail, Some(Detail::Task(_))) => {
                self.action(Action::TaskCurrent)
            }
            KeyCode::Char('l') if matches!(self.detail, Some(Detail::Task(_))) => {
                self.action(Action::TaskLinks)
            }
            KeyCode::Char(']') if self.task_history.history_mode => self.action(Action::EntryNext),
            KeyCode::Char('[') if self.task_history.history_mode => {
                self.action(Action::EntryPrevious)
            }
            KeyCode::Char('/') => self.action(Action::Filter),
            KeyCode::Char('?') => self.action(Action::Help),
            KeyCode::Char('q') => self.action(Action::Quit),
            KeyCode::Char('m') => self.action(Action::Menu),
            KeyCode::Char('e') if self.section == Section::Connection => {
                self.action(Action::Connection)
            }
            KeyCode::Char('s') if self.section == Section::Connection => {
                self.action(Action::SaveConnection)
            }
            KeyCode::Char('p') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                self.action(Action::Actions)
            }
            _ => {}
        }
    }
}
impl Drop for App {
    fn drop(&mut self) {
        if let Some(job) = self.connection_job.take() {
            job.abort();
        }
        self.cancel_detail();
    }
}
fn retryable(error: &anyhow::Error) -> bool {
    error.downcast_ref::<reqwest::Error>().is_some()
        || error
            .downcast_ref::<ApiFailure>()
            .is_some_and(|error| error.retryable || error.status >= 500)
}

mod runtime;
pub use runtime::run;
mod analytics_ui;
mod config_ui;
mod task_ui;
