//! Event-driven catalog and inspector. Network work never owns terminal input.

use crate::config::ConfigState;
use crate::model::{Alias, FILTER_FIELDS, Filters, Preview, StoredFile};
use crate::{
    download::{DownloadRequest, Outcome, Progress},
    transfer::Transfer,
};
use anyhow::Result;
use crossterm::event::{
    Event, EventStream, KeyCode, KeyEvent, KeyEventKind, KeyModifiers, MouseButton, MouseEventKind,
};
use futures_util::StreamExt;
use ratatui::layout::{Position, Rect};
use std::path::PathBuf;
use std::time::{Duration, Instant};
use tokio::sync::mpsc;
use tokio::task::JoinHandle;
use wingman_terminal::api::{ApiFailure, Meta, Page, ServiceClient};
use wingman_terminal::cache::PageCache;
use wingman_terminal::form::{Form, FormAction};
use wingman_terminal::operator::Commander;
use wingman_terminal::profile::{self, ConnectionSettings, Service};
use wingman_terminal::shell::{HitTarget, Pointer};
use wingman_terminal::terminal::TerminalSession;
use wingman_terminal::theme::{ColorDepth, Palette};
use wingman_terminal::{Arguments, text::inert};

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Menu,
    Navigate(usize),
    Select(String),
    Open,
    Back,
    Next,
    Previous,
    Refresh,
    Help,
    Quit,
    Filter,
    Connection,
    SaveConnection,
    Download,
    CancelTransfer,
    DrillDown(usize),
    ConfigEdit,
    ConfigApply,
    MoreNames,
    FirstNames,
    Alias(String),
    Palette,
    Edit(FormAction),
}

pub enum Message {
    Connected(u64, Result<Meta>),
    Catalog(u64, String, Result<Page<StoredFile>>),
    Names(u64, Result<Page<Alias>>),
    Preview(u64, Result<Preview>),
    Downloaded(Result<Outcome>),
    Progress(Progress),
    Commander(u64, Result<Commander>),
    ConfigLoaded(
        u64,
        Result<wingman_terminal::api::Versioned<wingman_terminal::operator::Config>>,
    ),
    ConfigApplied(Result<serde_json::Value>),
}

#[derive(Clone, Copy)]
pub enum FormKind {
    Filters,
    Connection,
    Download,
    Quit,
    ConfigEdit,
    ConfigReview,
    DiscardDraft,
}

pub struct App {
    pub client: Option<ServiceClient>,
    pub meta: Option<Meta>,
    pub settings: ConnectionSettings,
    pub profile_path: PathBuf,
    pub profile_name: String,
    pub section: usize,
    pub navigation: bool,
    pub help: bool,
    pub action_palette: Option<usize>,
    pub keyboard_focus: Option<Action>,
    pub status: String,
    pub error: Option<String>,
    pub filters: Filters,
    pub files: Option<Page<StoredFile>>,
    pub selected: usize,
    pub inspector: bool,
    pub preview: Option<Preview>,
    pub aliases: Option<Page<Alias>>,
    pub active_alias: Option<String>,
    pub detail_scroll: u16,
    pub detail_focus: bool,
    pub list_area: Rect,
    pub detail_area: Rect,
    pub hits: Vec<HitTarget<Action>>,
    pub pointer: Pointer<Action>,
    pub loading: bool,
    pub quit: bool,
    pub dirty: bool,
    pub form: Option<Form>,
    pub form_kind: FormKind,
    pub transfer: Option<Transfer>,
    pub download_directory: PathBuf,
    pub commander: Option<Commander>,
    pub metric_selection: usize,
    pub config: ConfigState,
    after_discard: Option<Action>,
    commander_read: Option<JoinHandle<()>>,
    commander_generation: u64,
    download_request: Option<DownloadRequest>,
    quit_after_transfer: bool,
    cursor: Option<String>,
    history: Vec<Option<String>>,
    pages: PageCache<Page<StoredFile>>,
    catalog_generation: u64,
    detail_generation: u64,
    names_generation: u64,
    names_read: Option<JoinHandle<()>>,
    connection_generation: u64,
    retry_at: Option<Instant>,
    retry_delay: Duration,
    catalog_read: Option<JoinHandle<()>>,
    detail_reads: Vec<JoinHandle<()>>,
    connection_read: Option<JoinHandle<()>>,
    sender: mpsc::Sender<Message>,
}

impl App {
    pub fn new(arguments: Arguments, sender: mpsc::Sender<Message>) -> Result<Self> {
        let profile_path = arguments
            .config
            .map(Ok)
            .unwrap_or_else(profile::default_path)?;
        let mut settings = profile::load(&profile_path, &arguments.profile, Service::FileStore)?;
        settings.url = profile::resolve_endpoint(
            arguments.url.as_deref(),
            std::env::var(Service::FileStore.environment_key())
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
            client: None,
            meta: None,
            settings,
            profile_path,
            profile_name: arguments.profile,
            section: 0,
            navigation: false,
            help: false,
            action_palette: None,
            keyboard_focus: None,
            status: "Connecting…".into(),
            error: None,
            filters: Filters::default(),
            files: None,
            selected: 0,
            inspector: false,
            preview: None,
            aliases: None,
            active_alias: None,
            detail_scroll: 0,
            detail_focus: false,
            list_area: Rect::default(),
            detail_area: Rect::default(),
            hits: vec![],
            pointer: Pointer::default(),
            loading: false,
            quit: false,
            dirty: true,
            form: None,
            form_kind: FormKind::Filters,
            transfer: None,
            download_directory: std::env::current_dir()?,
            commander: None,
            metric_selection: 0,
            config: ConfigState::default(),
            after_discard: None,
            commander_read: None,
            commander_generation: 0,
            download_request: None,
            quit_after_transfer: false,
            cursor: None,
            history: vec![],
            pages: PageCache::new(4),
            catalog_generation: 0,
            detail_generation: 0,
            names_generation: 0,
            names_read: None,
            connection_generation: 0,
            retry_at: None,
            retry_delay: Duration::from_secs(1),
            catalog_read: None,
            detail_reads: vec![],
            connection_read: None,
            sender,
        };
        app.connect();
        Ok(app)
    }

    pub fn connect(&mut self) {
        self.retry_at = None;
        self.connection_generation += 1;
        if let Some(read) = self.connection_read.take() {
            read.abort();
        }
        self.error = None;
        let Some(endpoint) = self.settings.url.as_deref() else {
            self.status = "No endpoint. Open Connection to choose an HTTPS service.".into();
            self.section = 3;
            self.connection_form();
            return;
        };
        match ServiceClient::new(
            endpoint,
            Service::FileStore,
            self.settings.ca_file.as_deref(),
        ) {
            Err(error) => self.error = Some(format!("{error:#}")),
            Ok(client) => {
                self.client = Some(client.clone());
                let sender = self.sender.clone();
                let generation = self.connection_generation;
                self.status = self.observation().map_or_else(
                    || "Connecting…".into(),
                    |time| format!("Reconnecting · as of {time}"),
                );
                self.connection_read = Some(tokio::spawn(async move {
                    let result = client.connect().await;
                    let _ = sender.send(Message::Connected(generation, result)).await;
                }));
            }
        }
    }

    fn confirm_discard(&mut self, action: Action) {
        self.form_kind = FormKind::DiscardDraft;
        self.after_discard = Some(action);
        self.form = Some(Form::new(
            "Discard the unsubmitted remote Config draft?",
            [],
            "Discard draft",
        ));
    }

    fn connection_form(&mut self) {
        if self.config.pending.is_some() {
            self.error = Some("Resolve the Config command at its original endpoint first. Open Config and press a to retry.".into());
            return;
        }
        if self.config.draft.is_some() {
            self.confirm_discard(Action::Connection);
            return;
        }
        if self.transfer.is_some() {
            self.error =
                Some("Finish or cancel the active download before switching connection.".into());
            return;
        }
        self.form_kind = FormKind::Connection;
        self.form = Some(Form::new(
            "Local Connection",
            [
                (
                    "HTTPS API base".into(),
                    self.settings.url.clone().unwrap_or_default(),
                ),
                (
                    "Additional CA file (empty uses host trust)".into(),
                    self.settings
                        .ca_file
                        .as_ref()
                        .map(|path| path.display().to_string())
                        .unwrap_or_default(),
                ),
                (
                    "Theme: material / monokai / solarized, -light / -dark".into(),
                    self.settings.theme.clone(),
                ),
                (
                    "Mouse: true / false".into(),
                    self.settings.mouse.to_string(),
                ),
                (
                    "Motion: true / false".into(),
                    self.settings.motion.to_string(),
                ),
            ],
            "Connect temporarily",
        ));
    }

    fn submit_connection(&mut self, form: Form) {
        let values = form.values();
        let validate = || -> Result<ConnectionSettings> {
            Palette::new(&values[2], ColorDepth::detect())?;
            let settings = ConnectionSettings {
                url: Some(values[0].trim().into()),
                ca_file: (!values[1].is_empty()).then(|| PathBuf::from(&values[1])),
                theme: values[2].clone(),
                mouse: values[3]
                    .parse()
                    .map_err(|_| anyhow::anyhow!("Mouse must be true or false"))?,
                motion: values[4]
                    .parse()
                    .map_err(|_| anyhow::anyhow!("Motion must be true or false"))?,
            };
            ServiceClient::new(
                settings.url.as_deref().unwrap_or_default(),
                Service::FileStore,
                settings.ca_file.as_deref(),
            )?;
            Ok(settings)
        };
        match validate() {
            Err(error) => {
                self.error = Some(format!("{error:#}"));
                self.form = Some(form);
            }
            Ok(settings) => {
                if let Some(read) = self.catalog_read.take() {
                    read.abort();
                }
                self.catalog_generation += 1;
                for read in self.detail_reads.drain(..) {
                    read.abort();
                }
                self.detail_generation += 1;
                self.names_generation += 1;
                if let Some(read) = self.names_read.take() {
                    read.abort();
                }
                self.pages.clear();
                self.files = None;
                self.aliases = None;
                self.preview = None;
                self.cursor = None;
                self.history.clear();
                self.inspector = false;
                self.meta = None;
                self.config = ConfigState::default();
                self.commander = None;
                self.commander_generation += 1;
                if let Some(read) = self.commander_read.take() {
                    read.abort();
                }
                self.client = None;
                self.settings = settings;
                self.connect();
            }
        }
    }

    pub fn current(&self) -> Option<&StoredFile> {
        self.files.as_ref()?.items.get(self.selected)
    }

    pub fn refresh(&mut self, cached: bool) {
        if self.meta.is_none() {
            self.connect();
            return;
        }
        let Some(client) = self.client.clone() else {
            return;
        };
        if self.section == 1 {
            self.config.load(client, self.sender.clone());
            return;
        }
        if self.section == 2 {
            self.commander_generation += 1;
            if let Some(read) = self.commander_read.take() {
                read.abort();
            }
            let sender = self.sender.clone();
            let generation = self.commander_generation;
            self.commander_read = Some(tokio::spawn(async move {
                let result = client.get("commander").await;
                let _ = sender.send(Message::Commander(generation, result)).await;
            }));
            return;
        }
        self.catalog_generation += 1;
        if let Some(read) = self.catalog_read.take() {
            read.abort();
        }
        self.error = None;
        let path = self.filters.path(self.cursor.as_deref());
        if cached && let Some(page) = self.pages.get(&path) {
            self.files = Some(page.clone());
            self.selected = 0;
            self.open_selection();
            return;
        }
        self.loading = true;
        self.status = self.observation().map_or_else(
            || "Loading catalog…".into(),
            |time| format!("Loading catalog… as of {time}"),
        );
        let generation = self.catalog_generation;
        let sender = self.sender.clone();
        self.catalog_read = Some(tokio::spawn(async move {
            let result = client.get(&path).await;
            let _ = sender
                .send(Message::Catalog(generation, path, result))
                .await;
        }));
    }

    pub fn open_selection(&mut self) {
        self.pointer.clear();
        self.active_alias = None;
        self.names_generation += 1;
        if let Some(read) = self.names_read.take() {
            read.abort();
        }
        self.detail_generation += 1;
        for read in self.detail_reads.drain(..) {
            read.abort();
        }
        self.preview = None;
        self.aliases = None;
        self.detail_scroll = 0;
        if !self.inspector {
            return;
        }
        let (Some(client), Some(row)) = (self.client.clone(), self.current()) else {
            return;
        };
        let hash = row.hash.clone();
        let media = row.media_type.clone();
        let generation = self.detail_generation;
        self.load_names(None);
        if media == "text/plain" {
            let sender = self.sender.clone();
            self.detail_reads.push(tokio::spawn(async move {
                let result = client.get(&format!("files/{hash}/preview")).await;
                let _ = sender.send(Message::Preview(generation, result)).await;
            }));
        }
    }

    fn load_names(&mut self, cursor: Option<&str>) {
        self.names_generation += 1;
        if let Some(read) = self.names_read.take() {
            read.abort();
        }
        let (Some(client), Some(file)) = (self.client.clone(), self.current()) else {
            return;
        };
        let mut path = format!("files/{}/names?limit=50", file.hash);
        if let Some(cursor) = cursor {
            let encoded: String = url::form_urlencoded::Serializer::new(String::new())
                .append_pair("cursor", cursor)
                .finish();
            path.push('&');
            path.push_str(&encoded);
        }
        let generation = self.names_generation;
        let sender = self.sender.clone();
        self.names_read = Some(tokio::spawn(async move {
            let result = client.get(&path).await;
            let _ = sender.send(Message::Names(generation, result)).await;
        }));
    }

    fn observation(&self) -> Option<&str> {
        match self.section {
            0 => self.files.as_ref().map(|page| page.as_of.as_str()),
            2 => self.commander.as_ref().map(|view| view.as_of.as_str()),
            _ => None,
        }
    }

    fn reconnect_after(&mut self, error: &anyhow::Error) {
        self.meta = None;
        let stale = self
            .observation()
            .map(|time| format!(" · as of {time}"))
            .unwrap_or_default();
        self.error = Some(format!("Reconnecting{stale} · r Retry · {error:#}"));
        self.retry_at = Some(Instant::now() + self.retry_delay);
        self.retry_delay = (self.retry_delay * 2).min(Duration::from_secs(30));
    }

    pub fn receive(&mut self, message: Message) {
        match message {
            Message::ConfigLoaded(generation, result) => self.config.loaded(generation, result),
            Message::ConfigApplied(result) => {
                if let Some(client) = self.client.clone() {
                    self.config.applied(result, client, self.sender.clone());
                }
            }
            Message::Commander(generation, result) if generation == self.commander_generation => {
                match result {
                    Ok(commander) => {
                        self.retry_delay = Duration::from_secs(1);
                        self.status = format!("Commander · as of {}", commander.as_of);
                        self.commander = Some(commander);
                        self.error = None;
                    }
                    Err(error)
                        if self.section == 2 && wingman_terminal::api::retryable_read(&error) =>
                    {
                        self.reconnect_after(&error)
                    }
                    Err(error) => {
                        self.error = Some(format!("Commander failed: {error:#}. Press r to retry."))
                    }
                }
            }
            Message::Progress(progress) => {
                if let Some(transfer) = &mut self.transfer {
                    transfer.progress = progress;
                }
            }
            Message::Downloaded(result) => {
                self.transfer = None;
                match result {
                    Ok(Outcome::Published(path)) => {
                        self.status = format!("Verified download saved: {}", path.display())
                    }
                    Ok(Outcome::Cancelled) => {
                        self.status = "Download cancelled. Partial bytes removed.".into()
                    }
                    Err(error) => self.error = Some(format!("Download failed: {error:#}")),
                }
                if self.quit_after_transfer {
                    self.quit = true;
                }
            }
            Message::Connected(generation, result) if generation == self.connection_generation => {
                match result {
                    Ok(meta) => {
                        self.retry_at = None;
                        self.status = self.observation().map_or_else(
                            || format!("Connected · {}", meta.server_time),
                            |time| format!("Refreshing · as of {time}"),
                        );
                        self.meta = Some(meta);
                        self.refresh(false);
                    }
                    Err(error) => {
                        self.reconnect_after(&error);
                    }
                }
            }
            Message::Catalog(generation, path, result) if generation == self.catalog_generation => {
                self.loading = false;
                match result {
                    Ok(page) => {
                        self.retry_delay = Duration::from_secs(1);
                        let selected_hash = self.current().map(|row| row.hash.clone());
                        self.selected = selected_hash
                            .and_then(|hash| page.items.iter().position(|row| row.hash == hash))
                            .unwrap_or(0);
                        self.status = format!(
                            "{} files · as of {} · / Filters · ? Help",
                            page.items.len(),
                            page.as_of
                        );
                        self.pages.insert(path, page.clone());
                        self.files = Some(page);
                        self.open_selection();
                    }
                    Err(error)
                        if self.section == 0 && wingman_terminal::api::retryable_read(&error) =>
                    {
                        self.reconnect_after(&error)
                    }
                    Err(error) => {
                        if error
                            .downcast_ref::<ApiFailure>()
                            .is_some_and(|error| error.status == 410)
                        {
                            self.cursor = None;
                            self.history.clear();
                            self.pages.clear();
                        }
                        self.error = Some(format!("Catalog failed: {error:#}. Press r to retry."));
                    }
                }
            }
            Message::Names(generation, result) if generation == self.names_generation => {
                self.pointer.clear();
                match result {
                    Ok(page) => {
                        self.active_alias = None;
                        self.aliases = Some(page);
                    }
                    Err(error) => self.error = Some(format!("Names failed: {error:#}")),
                }
            }
            Message::Preview(generation, result) if generation == self.detail_generation => {
                match result {
                    Ok(preview) => self.preview = Some(preview),
                    Err(error) => self.error = Some(format!("Preview failed: {error:#}")),
                }
            }
            _ => return,
        }
        self.dirty = true;
    }

    pub fn action(&mut self, action: Action) {
        self.keyboard_focus = None;
        if action != Action::Palette {
            self.action_palette = None;
        }
        match action {
            Action::Palette => self.action_palette = Some(0),
            Action::Alias(name) => self.active_alias = Some(name),
            Action::MoreNames => {
                if let Some(cursor) = self
                    .aliases
                    .as_ref()
                    .and_then(|page| page.next_cursor.clone())
                {
                    self.load_names(Some(&cursor));
                }
            }
            Action::FirstNames => self.load_names(None),
            Action::ConfigEdit => {
                if self.config.pending.is_some() {
                    self.error = Some("Retry the pending Config command before editing.".into());
                } else if self.config.version.is_some() {
                    self.form_kind = FormKind::ConfigEdit;
                    self.form = Some(Form::new(
                        "Remote Config — preview cap",
                        [("Preview bytes".into(), self.config.value())],
                        "Review change",
                    ));
                }
            }
            Action::ConfigApply => {
                if let Some(client) = self.client.clone()
                    && let Err(error) = self.config.apply(client, self.sender.clone())
                {
                    self.config.error = Some(format!("{error:#}"));
                }
            }
            Action::DrillDown(index) => {
                if let Some(metric) = self.commander.as_ref().and_then(|view| {
                    if index < view.metrics.len() {
                        view.metrics.get(index)
                    } else {
                        view.daily
                            .get(index - view.metrics.len())?
                            .metrics
                            .first()
                            .filter(|metric| metric.value.is_some())
                    }
                }) && let Some(drill_down) = &metric.drill_down
                {
                    self.filters = Filters(drill_down.query.clone());
                    self.cursor = None;
                    self.history.clear();
                    self.pages.clear();
                    self.inspector = false;
                    self.section = 0;
                    self.refresh(false);
                }
            }
            Action::Download => {
                if self.meta.is_none() || self.transfer.is_some() {
                    self.error = Some("Connect first and finish any active transfer.".into());
                } else if let Some(file) = self.current() {
                    if !file.available() {
                        self.error =
                            Some("Original unavailable. Refresh to check availability.".into());
                        self.dirty = true;
                        return;
                    }
                    let filename = crate::model::download_name(
                        self.active_alias.as_deref().unwrap_or(&file.display_name),
                        &file.hash,
                    );
                    let destination = self.download_directory.join(&filename);
                    self.download_request = Some(DownloadRequest {
                        hash: file.hash.clone(),
                        filename,
                        expected_bytes: file.bytes,
                        destination: destination.clone(),
                    });
                    self.form_kind = FormKind::Download;
                    self.form = Some(Form::new(
                        "Download original — existing files are preserved",
                        [(
                            "Destination filename".into(),
                            destination.display().to_string(),
                        )],
                        "Download",
                    ));
                }
            }
            Action::CancelTransfer => {
                if let Some(transfer) = &self.transfer {
                    transfer.cancellation.cancel();
                    self.status = "Cancelling download…".into();
                }
            }
            Action::Connection => self.connection_form(),
            Action::SaveConnection => {
                if self.meta.is_none() {
                    self.error =
                        Some("Connect and verify the service before saving its URL.".into());
                } else if let Err(error) = profile::save(
                    &self.profile_path,
                    &self.profile_name,
                    Service::FileStore,
                    &self.settings,
                ) {
                    self.error = Some(format!("{error:#}"));
                } else {
                    self.status = "Local connection profile saved.".into();
                    self.error = None;
                }
            }
            Action::Filter => {
                self.form_kind = FormKind::Filters;
                self.form = Some(Form::new(
                    "Filters",
                    FILTER_FIELDS.iter().map(|(key, label)| {
                        (
                            label.to_string(),
                            self.filters.0.get(*key).cloned().unwrap_or_default(),
                        )
                    }),
                    "Apply filters",
                ));
            }
            Action::Edit(action) => match action {
                FormAction::Focus(index) => {
                    if let Some(form) = &mut self.form {
                        form.focus = index;
                    }
                }
                FormAction::Cancel => {
                    if matches!(self.form_kind, FormKind::ConfigEdit) {
                        if let Some(form) = &self.form
                            && form.values()[0] != self.config.value()
                        {
                            self.config.draft = Some(form.values()[0].clone());
                        }
                        if self.config.draft.is_some() {
                            self.confirm_discard(Action::Navigate(1));
                        } else {
                            self.form = None;
                        }
                    } else {
                        self.form = None;
                    }
                }
                FormAction::Submit => {
                    if let Some(form) = self.form.take() {
                        match self.form_kind {
                            FormKind::ConfigEdit => {
                                match self.config.edit(form.values()[0].clone()) {
                                    Ok(()) => {
                                        self.form_kind = FormKind::ConfigReview;
                                        self.form = Some(Form::new(
                                            &format!(
                                                "Apply {} bytes to remote File Store?",
                                                self.config.value()
                                            ),
                                            [],
                                            "Apply remote change",
                                        ));
                                    }
                                    Err(error) => {
                                        self.config.error = Some(format!("{error:#}"));
                                        self.form = Some(form);
                                    }
                                }
                                self.dirty = true;
                                return;
                            }
                            FormKind::ConfigReview => {
                                self.action(Action::ConfigApply);
                                self.dirty = true;
                                return;
                            }
                            FormKind::DiscardDraft => {
                                self.config.draft = None;
                                if let Some(action) = self.after_discard.take() {
                                    self.action(action);
                                }
                                self.dirty = true;
                                return;
                            }
                            FormKind::Quit => {
                                self.quit_after_transfer = true;
                                self.action(Action::CancelTransfer);
                                self.dirty = true;
                                return;
                            }
                            FormKind::Download => {
                                if let (Some(mut request), Some(client)) =
                                    (self.download_request.take(), self.client.clone())
                                {
                                    request.destination = PathBuf::from(&form.values()[0]);
                                    self.download_directory = request
                                        .destination
                                        .parent()
                                        .unwrap_or(std::path::Path::new("."))
                                        .to_owned();
                                    self.error = None;
                                    self.transfer =
                                        Some(Transfer::start(client, request, self.sender.clone()));
                                }
                                self.dirty = true;
                                return;
                            }
                            _ => {}
                        }
                        if matches!(self.form_kind, FormKind::Connection) {
                            self.submit_connection(form);
                            self.dirty = true;
                            return;
                        }
                        self.filters = Filters(
                            FILTER_FIELDS
                                .iter()
                                .zip(form.values())
                                .map(|((key, _), value)| (key.to_string(), value))
                                .collect(),
                        );
                        self.cursor = None;
                        self.history.clear();
                        self.pages.clear();
                        self.inspector = false;
                        self.refresh(false);
                    }
                }
            },
            Action::Menu => self.navigation = !self.navigation,
            Action::Navigate(section) => {
                self.section = section;
                self.navigation = false;
                self.help = false;
                self.refresh(false);
            }
            Action::Select(hash) => {
                if let Some(index) = self
                    .files
                    .as_ref()
                    .and_then(|page| page.items.iter().position(|row| row.hash == hash))
                {
                    self.selected = index;
                    self.inspector = true;
                    self.detail_focus = true;
                    self.open_selection();
                }
            }
            Action::Open => {
                self.inspector = true;
                self.detail_focus = true;
                self.open_selection();
            }
            Action::Back => {
                self.inspector = false;
                self.detail_focus = false;
                self.open_selection();
            }
            Action::Next => {
                if let Some(next) = self
                    .files
                    .as_ref()
                    .and_then(|page| page.next_cursor.clone())
                {
                    self.history.push(self.cursor.take());
                    if self.history.len() > 64 {
                        self.history.remove(0);
                    }
                    self.cursor = Some(next);
                    self.refresh(true);
                }
            }
            Action::Previous => {
                if let Some(previous) = self.history.pop() {
                    self.cursor = previous;
                    self.refresh(true);
                }
            }
            Action::Refresh => self.refresh(false),
            Action::Help => self.help = !self.help,
            Action::Quit => {
                if self.config.pending.is_some() {
                    self.error = Some("Resolve the pending Config command before quitting. Open Config and press a to retry.".into());
                    self.dirty = true;
                    return;
                }
                if self.config.draft.is_some() {
                    self.confirm_discard(Action::Quit);
                    self.dirty = true;
                    return;
                }
                if self.transfer.is_some() {
                    self.form_kind = FormKind::Quit;
                    self.form = Some(Form::new(
                        "Download active — cancel transfer and quit?",
                        [],
                        "Cancel transfer and quit",
                    ));
                } else {
                    self.quit = true;
                }
            }
        }
        self.dirty = true;
    }

    pub fn move_selection(&mut self, delta: isize) {
        if matches!(self.section, 1 | 3) {
            self.detail_scroll = self
                .detail_scroll
                .saturating_add_signed(delta.clamp(-100, 100) as i16);
            self.dirty = true;
            return;
        }
        if self.section == 2 {
            let count = self
                .commander
                .as_ref()
                .map_or(0, |view| view.metrics.len() + view.daily.len());
            self.metric_selection = self
                .metric_selection
                .saturating_add_signed(delta)
                .min(count.saturating_sub(1));
            self.dirty = true;
            return;
        }
        if self.detail_focus {
            self.detail_scroll = self
                .detail_scroll
                .saturating_add_signed(delta.clamp(-100, 100) as i16);
        } else if let Some(page) = &self.files {
            self.selected = self
                .selected
                .saturating_add_signed(delta)
                .min(page.items.len().saturating_sub(1));
            self.open_selection();
        }
        self.dirty = true;
    }

    pub fn key(&mut self, key: KeyEvent) {
        if key.kind == KeyEventKind::Release {
            return;
        }
        self.pointer.clear();
        let control = key.modifiers.contains(KeyModifiers::CONTROL);
        if control && key.code == KeyCode::Char('c') {
            if matches!(self.form_kind, FormKind::ConfigEdit)
                && let Some(form) = &self.form
            {
                self.config.draft = Some(form.values()[0].clone());
            }
            self.form = None;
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
        if control && key.code == KeyCode::Char('p') {
            self.action(Action::Palette);
            return;
        }
        if let Some(index) = self.action_palette {
            match key.code {
                KeyCode::Down | KeyCode::Char('j') => {
                    self.action_palette = Some((index + 1) % crate::view::COMMANDS.len())
                }
                KeyCode::Up | KeyCode::Char('k') => {
                    self.action_palette = Some(
                        (index + crate::view::COMMANDS.len() - 1) % crate::view::COMMANDS.len(),
                    )
                }
                KeyCode::Enter => self.action(crate::view::COMMANDS[index].1.clone()),
                KeyCode::Esc => self.action_palette = None,
                _ => {}
            }
            self.dirty = true;
            return;
        }
        if self.help {
            if matches!(key.code, KeyCode::Esc | KeyCode::Char('?')) {
                self.help = false;
                self.dirty = true;
            }
            return;
        }
        if self.navigation {
            match key.code {
                KeyCode::Down | KeyCode::Char('j') => self.section = (self.section + 1) % 4,
                KeyCode::Up | KeyCode::Char('k') => self.section = (self.section + 3) % 4,
                KeyCode::Enter => self.action(Action::Navigate(self.section)),
                KeyCode::Esc => self.navigation = false,
                _ => {}
            }
            self.dirty = true;
            return;
        }
        if matches!(key.code, KeyCode::Tab | KeyCode::BackTab) && !self.hits.is_empty() {
            let current = self
                .keyboard_focus
                .as_ref()
                .and_then(|action| self.hits.iter().position(|hit| hit.action == *action));
            let count = self.hits.len();
            let index = if key.code == KeyCode::Tab {
                current.map_or(0, |index| (index + 1) % count)
            } else {
                current.map_or(count - 1, |index| (index + count - 1) % count)
            };
            self.keyboard_focus = Some(self.hits[index].action.clone());
            self.dirty = true;
            return;
        }
        if key.code == KeyCode::Enter
            && let Some(action) = self.keyboard_focus.take()
        {
            self.action(action);
            return;
        }
        self.keyboard_focus = None;
        match key.code {
            KeyCode::Char('q') => self.action(Action::Quit),
            KeyCode::Char('?') => self.action(Action::Help),
            KeyCode::Char('m') => self.action(Action::Menu),
            KeyCode::Char('r') => self.action(Action::Refresh),
            KeyCode::Char('/') => self.action(Action::Filter),
            KeyCode::Char('e') if self.section == 3 => self.action(Action::Connection),
            KeyCode::Char('e') if self.section == 1 => self.action(Action::ConfigEdit),
            KeyCode::Char('a') if self.section == 1 => self.action(Action::ConfigApply),
            KeyCode::Char('a') if self.section == 0 && self.inspector => {
                if let Some(names) = &self.aliases
                    && !names.items.is_empty()
                {
                    let index = self
                        .active_alias
                        .as_ref()
                        .and_then(|active| {
                            names.items.iter().position(|item| item.filename == *active)
                        })
                        .map_or(0, |index| (index + 1) % names.items.len());
                    self.action(Action::Alias(names.items[index].filename.clone()));
                }
            }
            KeyCode::Char('n') if self.inspector => self.action(Action::MoreNames),
            KeyCode::Char('b') if self.inspector => self.action(Action::FirstNames),
            KeyCode::Char('s') if self.section == 3 => self.action(Action::SaveConnection),
            KeyCode::Char('d') if self.section == 0 => self.action(Action::Download),
            KeyCode::Char('x') => self.action(Action::CancelTransfer),
            KeyCode::Down | KeyCode::Char('j') => self.move_selection(1),
            KeyCode::Up | KeyCode::Char('k') => self.move_selection(-1),
            KeyCode::PageDown if self.detail_focus && self.inspector => self.move_selection(
                isize::try_from(self.detail_area.height.saturating_sub(4)).unwrap_or(100),
            ),
            KeyCode::PageUp if self.detail_focus && self.inspector => self.move_selection(
                -isize::try_from(self.detail_area.height.saturating_sub(4)).unwrap_or(0),
            ),
            KeyCode::PageDown => self.action(Action::Next),
            KeyCode::PageUp => self.action(Action::Previous),
            KeyCode::Home if self.detail_focus && self.inspector => self.detail_scroll = 0,
            KeyCode::End if self.detail_focus && self.inspector => self.detail_scroll = u16::MAX,
            KeyCode::Home => {
                self.metric_selection = 0;
                self.selected = 0;
                self.detail_scroll = 0;
                self.open_selection();
            }
            KeyCode::End => {
                self.metric_selection = self.commander.as_ref().map_or(0, |view| {
                    (view.metrics.len() + view.daily.len()).saturating_sub(1)
                });
                self.selected = self
                    .files
                    .as_ref()
                    .map_or(0, |page| page.items.len().saturating_sub(1));
                self.open_selection();
            }
            KeyCode::Enter if self.section == 0 => self.action(Action::Open),
            KeyCode::Enter if self.section == 2 => {
                self.action(Action::DrillDown(self.metric_selection))
            }
            KeyCode::Left if self.inspector => self.detail_focus = false,
            KeyCode::Right if self.inspector => self.detail_focus = true,
            KeyCode::Esc if self.inspector => self.action(Action::Back),
            _ => {}
        }
        self.dirty = true;
    }
}

impl Drop for App {
    fn drop(&mut self) {
        if let Some(read) = self.names_read.take() {
            read.abort();
        }
        if let Some(read) = self.commander_read.take() {
            read.abort();
        }
        if let Some(transfer) = &self.transfer {
            transfer.cancellation.cancel();
        }
        if let Some(read) = self.catalog_read.take() {
            read.abort();
        }
        if let Some(read) = self.connection_read.take() {
            read.abort();
        }
        for read in self.detail_reads.drain(..) {
            read.abort();
        }
    }
}

pub async fn run(arguments: Arguments) -> Result<()> {
    let (sender, mut receiver) = mpsc::channel(16);
    let mut app = App::new(arguments, sender)?;
    let mut terminal = TerminalSession::enter(app.settings.mouse)?;
    let mut events = EventStream::new();
    let mut next_paint = Instant::now();
    let mut mouse = app.settings.mouse;
    #[cfg(unix)]
    let mut suspend = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::from_raw(
        wingman_terminal::terminal::SUSPEND_SIGNAL,
    ))?;
    #[cfg(unix)]
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    while !app.quit {
        if app.dirty && Instant::now() >= next_paint {
            if app.settings.mouse != mouse {
                mouse = app.settings.mouse;
                terminal.set_mouse(mouse)?;
            }
            let palette = Palette::new(&app.settings.theme, ColorDepth::detect())?;
            terminal
                .screen
                .draw(|frame| crate::view::draw(frame, &mut app, palette))?;
            app.dirty = false;
            next_paint = Instant::now() + Duration::from_millis(33);
        }
        let retry_deadline = app
            .retry_at
            .unwrap_or_else(|| Instant::now() + Duration::from_secs(3600));
        tokio::select! {
            event = events.next() => match event {
                Some(Ok(Event::Key(key))) if key.code == KeyCode::Char('z') && key.modifiers.contains(KeyModifiers::CONTROL) => {
                    terminal.suspend_process()?; app.dirty = true;
                }
                Some(Ok(Event::Key(key))) => app.key(key),
                Some(Ok(Event::Resize(_, _))) => { app.pointer.clear(); app.dirty = true; }
                Some(Ok(Event::Paste(text))) => if let Some(form) = &mut app.form { form.paste(&text); app.dirty = true; },
                Some(Ok(Event::Mouse(event))) if app.settings.mouse => {
                    let position = Position::new(event.column, event.row);
                    match event.kind {
                        MouseEventKind::Down(MouseButton::Left) => app.pointer.press(position, &app.hits),
                        MouseEventKind::Up(MouseButton::Left) => if let Some(action) = app.pointer.release(position, &app.hits) {
                            if let Action::Edit(FormAction::Focus(index)) = &action
                                && let Some(target) = app.hits.iter().find(|target| target.action == action)
                                && let Some(form) = &mut app.form {
                                form.click(*index, usize::from(position.x - target.area.x), target.area.width.into());
                            }
                            app.action(action);
                        },
                        MouseEventKind::ScrollDown | MouseEventKind::ScrollUp if app.form.is_none() && app.action_palette.is_none() && !app.help => {
                            if app.section == 0 {
                                if app.detail_area.contains(position) { app.detail_focus = true; }
                                else if app.list_area.contains(position) { app.detail_focus = false; }
                                else { continue; }
                            }
                            app.move_selection(if event.kind == MouseEventKind::ScrollDown { 3 } else { -3 });
                        }
                        _ => {},
                    }
                }
                Some(Err(error)) => return Err(error.into()),
                None => break,
                _ => {},
            },
            Some(message) = receiver.recv() => app.receive(message),
            _ = tokio::time::sleep_until(retry_deadline.into()), if app.retry_at.is_some() => { app.connect(); app.dirty = true; },
            _ = tokio::time::sleep_until(next_paint.into()), if app.dirty => {},
            _ = terminate.recv() => break,
            _ = tokio::signal::ctrl_c() => app.action(Action::Quit),
            _ = suspend.recv() => { terminal.suspend_process()?; app.dirty = true; },
        }
    }
    if let Some(transfer) = app.transfer.take() {
        transfer.cancellation.cancel();
        // Drain the final acknowledgement while waiting so a full result queue
        // cannot prevent the transfer from cleaning up on termination.
        let mut handle = transfer.handle;
        loop {
            tokio::select! { _ = &mut handle => break, _ = receiver.recv() => {} }
        }
    }
    drop(terminal);
    if let Some(error) = &app.error {
        eprintln!("{}", inert(error));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn app() -> App {
        let (sender, _) = mpsc::channel(16);
        App::new(
            Arguments {
                url: None,
                profile: "test".into(),
                no_mouse: true,
                ca_file: None,
                config: Some(PathBuf::from("/nonexistent/wingman-test-profiles.toml")),
            },
            sender,
        )
        .unwrap()
    }

    fn page(hash: &str) -> Page<StoredFile> {
        Page {
            items: vec![StoredFile {
                hash: hash.repeat(64),
                display_name: "\x1b[31mcontract.txt".into(),
                alias_count: 0,
                media_type: "text/plain".into(),
                bytes: 10,
                first_stored_at: "2026-12-01T00:00:00Z".into(),
                availability: "available".into(),
            }],
            next_cursor: None,
            as_of: "now".into(),
            snapshot: "snapshot".into(),
        }
    }

    #[tokio::test]
    async fn superseded_catalog_and_preview_cannot_replace_current_selection() {
        let mut app = app();
        app.catalog_generation = 2;
        app.receive(Message::Catalog(2, "current".into(), Ok(page("b"))));
        app.receive(Message::Catalog(1, "old".into(), Ok(page("a"))));
        assert_eq!(app.current().unwrap().hash, "b".repeat(64));
        let generation = app.detail_generation;
        app.receive(Message::Preview(
            generation - 1,
            Ok(Preview {
                kind: "text".into(),
                state: "available".into(),
                text: Some("old output".into()),
                truncated: false,
            }),
        ));
        assert!(app.preview.is_none());
    }

    #[tokio::test]
    async fn narrow_and_wide_frames_render_remote_names_inertly() {
        use ratatui::{Terminal, backend::TestBackend};
        let mut app = app();
        app.section = 0;
        app.form = None;
        app.files = Some(page("a"));
        app.inspector = true;
        for (width, height) in [(60, 16), (80, 24), (160, 48)] {
            let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
            terminal
                .draw(|frame| {
                    crate::view::draw(
                        frame,
                        &mut app,
                        Palette::new("material-dark", ColorDepth::Monochrome).unwrap(),
                    )
                })
                .unwrap();
            let buffer = terminal.backend().buffer();
            assert!(
                buffer
                    .content()
                    .iter()
                    .all(|cell| !cell.symbol().contains('\x1b'))
            );
            assert!(
                buffer
                    .content()
                    .iter()
                    .map(|cell| cell.symbol())
                    .collect::<String>()
                    .contains("contract.txt")
            );
        }
    }
}
