mod direct;
mod live;
mod managed;
mod markdown;
mod model;
mod session;
mod timeline;
mod view;

use anyhow::{Result, anyhow};
use clap::Parser;
use crossterm::event::{
    Event, EventStream, KeyCode, KeyEvent, KeyEventKind, KeyModifiers, MouseButton, MouseEventKind,
};
use direct::{Creation, Draft, SettingsEditor};
use futures_util::StreamExt;
use live::{Control, Dialog, Live, Pending, Receipt, Update};
use managed::{Command as ManagedCommand, Managed, PageMove, Receipt as ManagedReceipt, Target};
use model::{Conversation, Instance, page_path};
use ratatui::{layout::Position, widgets::ListState};
use session::{LastThread, Options, ThemePicker};
use std::{
    collections::{HashMap, VecDeque},
    io::{self, IsTerminal},
    path::PathBuf,
    time::Duration,
};
use timeline::{Disclosure, Timeline};
use tokio::{task::JoinHandle, time::Instant};
use uuid::Uuid;
use wingman_client::{
    api::{ApiFailure, Meta, Page, ServiceClient},
    coding::{Attachment, CodingState, TurnReceipt, upload},
    profile::{self, ConnectionSettings, Service},
};
use wingman_terminal::{
    form::{Form, FormAction},
    reader::Reader,
    shell::{HitTarget, Pointer},
    terminal::{SUSPEND_SIGNAL, TerminalSession},
    text::inert,
    theme::{ColorDepth, THEMES},
};

#[derive(Clone, PartialEq, Eq)]
enum Action {
    Menu,
    History,
    Theme,
    ChooseTheme(&'static str),
    MenuItem(usize),
    Prepared,
    Refresh,
    Connection,
    Help,
    Navigate(String),
    Create,
    Compose,
    Send,
    Attach,
    Rail,
    Disclose(Disclosure),
    Settings,
    Control(Control, String),
    Decisions(String),
    RetryControl,
    LiveForm(FormAction),
    Manage(Target),
    ManagedForm(FormAction),
    Form(FormAction),
}

#[derive(Copy, Clone)]
enum Direction {
    First,
    Previous,
    Next,
}

enum Reply {
    Connected(ServiceClient, Meta),
    Fleet(Page<Instance>, Option<String>, Direction),
    Transcript(Conversation, Option<String>),
    Coding(CodingState, Option<Box<Instance>>),
    Catalog(Box<Creation>),
    Initial(Box<InitialThread>),
    Settings(Box<SettingsEditor>),
}

struct InitialThread {
    result: Result<Instance>,
    fallback: Option<Instance>,
    explicit: bool,
}

struct ReaderPosition {
    cursor: Option<String>,
    anchor: usize,
}

type Scope = (String, String);

enum WriteReply {
    Sent(Scope, Result<TurnReceipt>),
    Attached(Scope, Result<Attachment>),
    Created(Result<Instance>),
    Settings(Result<Instance>),
    Live(Scope, Result<Receipt>),
    Managed(Scope, Result<ManagedReceipt>),
}

#[derive(Clone, Copy)]
enum FormMode {
    Connection,
    Creation,
    Attachment,
}

struct App {
    settings: ConnectionSettings,
    saved: ConnectionSettings,
    prefs: PathBuf,
    profile: String,
    client: Option<ServiceClient>,
    meta: Option<Meta>,
    deployment: String,
    endpoint_identity: String,
    coding_enabled: bool,
    coding: Option<CodingState>,
    live: Live,
    live_dialog: Option<Dialog>,
    pending_control: HashMap<Scope, Pending>,
    control_status: Option<String>,
    poll_at: Option<Instant>,
    drafts: HashMap<Scope, Draft>,
    composing: bool,
    prepared: bool,
    file_store: ConnectionSettings,
    formation_settings: ConnectionSettings,
    managed: Managed,
    pending_managed: HashMap<Scope, ManagedCommand>,
    form_mode: FormMode,
    creation: Option<Creation>,
    model_settings: Option<SettingsEditor>,
    inspected: Option<Instance>,
    write: Option<JoinHandle<WriteReply>>,
    form: Option<Form>,
    menu: Option<usize>,
    theme_picker: Option<ThemePicker>,
    explicit_thread: Option<Uuid>,
    starting: bool,
    help: bool,
    history: bool,
    fleet: Option<Page<Instance>>,
    fleet_cursor: Option<String>,
    back: VecDeque<Option<String>>,
    selection: ListState,
    reading: bool,
    rail: Option<bool>,
    timeline: Timeline,
    transcript: Option<Conversation>,
    transcript_cursor: Option<String>,
    reader: Reader,
    reader_positions: HashMap<Scope, ReaderPosition>,
    pending_end: bool,
    job: Option<JoinHandle<Result<Reply>>>,
    error: Option<String>,
    targets: Vec<HitTarget<Action>>,
    detail_rows: usize,
    detail_cols: usize,
}

impl App {
    fn new(options: Options) -> Result<Self> {
        let Options {
            connection: args,
            thread,
        } = options;
        let path = args.config.map_or_else(profile::default_path, Ok)?;
        let baseline = profile::load(&path, &args.profile, Service::Hangar)?;
        let mut file_store = profile::load(&path, &args.profile, Service::FileStore)?;
        file_store.url = profile::resolve_endpoint(
            None,
            std::env::var(Service::FileStore.environment_key())
                .ok()
                .as_deref(),
            file_store.url.as_deref(),
        );
        let mut formation_settings = profile::load(&path, &args.profile, Service::Formation)?;
        formation_settings.url = profile::resolve_endpoint(
            None,
            std::env::var(Service::Formation.environment_key())
                .ok()
                .as_deref(),
            formation_settings.url.as_deref(),
        );
        let prefs = path.with_extension("coding-terminal.toml");
        let saved = profile::load(&prefs, &args.profile, Service::Hangar)?;
        let mut settings = saved.clone();
        settings.url = profile::resolve_endpoint(
            args.url.as_deref(),
            std::env::var(Service::Hangar.environment_key())
                .ok()
                .as_deref(),
            saved.url.as_deref().or(baseline.url.as_deref()),
        );
        settings.ca_file = args.ca_file.or(settings.ca_file).or(baseline.ca_file);
        settings.mouse &= !args.no_mouse;
        if !THEMES.contains(&settings.theme.as_str()) {
            settings.theme = ConnectionSettings::default().theme;
        }
        Ok(Self {
            settings,
            saved,
            prefs,
            profile: args.profile,
            client: None,
            meta: None,
            deployment: String::new(),
            endpoint_identity: String::new(),
            coding_enabled: false,
            coding: None,
            live: Live::default(),
            live_dialog: None,
            pending_control: HashMap::new(),
            control_status: None,
            poll_at: None,
            drafts: HashMap::new(),
            composing: false,
            prepared: false,
            file_store,
            formation_settings,
            managed: Managed::default(),
            pending_managed: HashMap::new(),
            form_mode: FormMode::Connection,
            creation: None,
            model_settings: None,
            inspected: None,
            write: None,
            form: None,
            menu: None,
            theme_picker: None,
            explicit_thread: thread,
            starting: true,
            help: false,
            history: false,
            fleet: None,
            fleet_cursor: None,
            back: VecDeque::new(),
            selection: ListState::default(),
            reading: false,
            rail: None,
            timeline: Timeline::default(),
            transcript: None,
            transcript_cursor: None,
            reader: Reader::default(),
            reader_positions: HashMap::new(),
            pending_end: false,
            job: None,
            error: None,
            targets: vec![],
            detail_rows: 1,
            detail_cols: 80,
        })
    }

    fn stop_read(&mut self) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
    }

    fn connect(&mut self) {
        self.stop_read();
        self.remember_reader();
        self.client = None;
        self.meta = None;
        self.deployment.clear();
        self.endpoint_identity.clear();
        self.coding_enabled = false;
        self.starting = true;
        self.rail = None;
        self.history = false;
        self.clear_thread();
        self.creation = None;
        self.fleet = None;
        self.fleet_cursor = None;
        self.back.clear();
        self.selection = ListState::default();
        self.reading = false;
        self.transcript = None;
        self.transcript_cursor = None;
        self.error = None;
        let Some(url) = self.settings.url.clone() else {
            self.connection_form();
            return;
        };
        let ca = self.settings.ca_file.clone();
        self.job = Some(tokio::spawn(async move {
            let client = ServiceClient::new(&url, Service::Hangar, ca.as_deref())?;
            let meta = client.connect().await?;
            Ok(Reply::Connected(client, meta))
        }));
    }

    fn fleet(&mut self, direction: Direction) {
        let Some(client) = self.client.clone() else {
            return;
        };
        let cursor = match direction {
            Direction::First => None,
            Direction::Previous => match self.back.back() {
                Some(cursor) => cursor.clone(),
                None => return,
            },
            Direction::Next => match self
                .fleet
                .as_ref()
                .and_then(|page| page.next_cursor.clone())
            {
                Some(cursor) => Some(cursor),
                None => return,
            },
        };
        self.stop_read();
        let status = if self.history { "ended" } else { "open" };
        let path = page_path("instances", Some(status), cursor.as_deref());
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Fleet(client.get(&path).await?, cursor, direction))
        }));
    }

    fn load_transcript(&mut self, direction: Direction) {
        let Some(client) = self.client.clone() else {
            return;
        };
        let Some(id) = self.current().and_then(|i| i.conversation_id.as_deref()) else {
            return;
        };
        let restoring = self.transcript.is_none() && matches!(direction, Direction::First);
        let restored = restoring
            .then(|| self.scope())
            .flatten()
            .and_then(|scope| self.reader_positions.get(&scope));
        let cursor = match direction {
            Direction::First => restored.and_then(|position| position.cursor.as_deref()),
            Direction::Previous => self
                .transcript
                .as_ref()
                .and_then(|w| w.previous_cursor.as_deref()),
            Direction::Next => self
                .transcript
                .as_ref()
                .and_then(|w| w.next_cursor.as_deref()),
        };
        if cursor.is_none() && !matches!(direction, Direction::First) {
            return;
        }
        let resource = format!("conversations/{id}/entries");
        let path = page_path(&resource, None, cursor);
        let cursor = cursor.map(str::to_owned);
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            match client.get(&path).await {
                Ok(window) => Ok(Reply::Transcript(window, cursor)),
                Err(error)
                    if restoring
                        && cursor.is_some()
                        && error
                            .downcast_ref::<ApiFailure>()
                            .is_some_and(|failure| failure.code == "invalid_cursor") =>
                {
                    let latest = page_path(&resource, None, None);
                    Ok(Reply::Transcript(client.get(&latest).await?, None))
                }
                Err(error) => Err(error),
            }
        }));
    }

    fn current(&self) -> Option<&Instance> {
        if self.reading && self.inspected.is_some() {
            return self.inspected.as_ref();
        }
        self.fleet.as_ref()?.items.get(self.selection.selected()?)
    }

    fn reply(&mut self, result: Result<Reply>) {
        match result {
            Ok(Reply::Connected(client, meta)) => {
                let identity = &meta.cluster.as_ref().unwrap_or(&meta.deployment).id;
                self.endpoint_identity = format!("{}#{identity}", client.base);
                self.coding_enabled = meta.capabilities.iter().any(|item| item == "coding_turns");
                self.deployment = model::label(&meta.deployment).into();
                self.client = Some(client);
                self.meta = Some(meta);
                self.fleet(Direction::First);
            }
            Ok(Reply::Fleet(page, cursor, direction)) => {
                let selected = self.current().map(|i| i.id.as_str());
                self.selection.select(
                    page.items
                        .iter()
                        .position(|i| Some(i.id.as_str()) == selected)
                        .or_else(|| (!page.items.is_empty()).then_some(0)),
                );
                match direction {
                    Direction::First => self.back.clear(),
                    Direction::Next => {
                        self.back.push_back(self.fleet_cursor.take());
                        if self.back.len() > 64 {
                            self.back.pop_front();
                        }
                    }
                    Direction::Previous => {
                        self.back.pop_back();
                    }
                }
                self.fleet_cursor = cursor;
                self.fleet = Some(page);
                if self.starting {
                    self.starting = false;
                    self.initial_thread();
                }
            }
            Ok(Reply::Initial(selection)) => {
                let InitialThread {
                    result,
                    fallback,
                    explicit,
                } = *selection;
                match result {
                    Ok(instance) if explicit || instance.status != "ended" => {
                        self.open_thread(instance)
                    }
                    other => {
                        if let Some(instance) = fallback {
                            self.open_thread(instance);
                        }
                        if explicit && let Err(error) = other {
                            self.error = Some(format!("Open requested thread · {error}"));
                        }
                    }
                }
            }
            Ok(Reply::Transcript(window, cursor)) => {
                if let Some(turn) = self.coding.as_ref().and_then(|state| state.turn.as_ref())
                    && turn
                        .output_entry_id
                        .as_deref()
                        .is_some_and(|id| window.contains(id))
                {
                    self.live.text.clear();
                    self.live.work = None;
                }
                let first = self.transcript.is_none();
                let has_newer = window.next_cursor.is_some();
                let restored = if first {
                    self.scope()
                        .and_then(|scope| self.reader_positions.remove(&scope))
                        .filter(|position| position.cursor == cursor)
                } else {
                    None
                };
                self.transcript_cursor = cursor;
                self.transcript = Some(window);
                self.refresh_timeline();
                if let Some(position) = restored {
                    self.reader.seek(position.anchor);
                    self.pending_end = false;
                } else if has_newer {
                    self.reader.start();
                    self.pending_end = false;
                } else if first {
                    self.pending_end = true;
                }
            }
            Ok(Reply::Coding(state, instance)) => {
                if let Some(instance) = instance {
                    self.inspected = Some(*instance);
                }
                if !self.live.connected {
                    self.apply_coding(state);
                }
                if self
                    .current()
                    .is_some_and(|instance| instance.status == "provisioning")
                    || (!self.live.connected
                        && (self.active_turn()
                            || self.draft().is_some_and(|draft| draft.pending.is_some())))
                {
                    self.poll_at = Some(Instant::now() + Duration::from_secs(2));
                }
            }
            Ok(Reply::Catalog(creation)) => {
                self.form_mode = FormMode::Creation;
                self.form = Some(creation.form());
                self.creation = Some(*creation);
            }
            Ok(Reply::Settings(settings)) => {
                self.form = Some(settings.form());
                self.model_settings = Some(*settings);
            }
            Err(error) => {
                if self.reading && self.coding_enabled && self.poll_at.is_none() {
                    self.poll_at = Some(Instant::now() + Duration::from_secs(5));
                }
                self.error = Some(error.to_string());
            }
        }
    }

    fn initial_thread(&mut self) {
        let saved = LastThread::new(&self.prefs, &self.endpoint_identity).load();
        let explicit = self.explicit_thread.take();
        let fallback = self
            .fleet
            .as_ref()
            .and_then(|page| page.items.first())
            .cloned();
        if let Some(id) = explicit.or(saved) {
            let id = id.to_string();
            if let Some(instance) = self
                .fleet
                .as_ref()
                .and_then(|page| page.items.iter().find(|instance| instance.id == id))
                .cloned()
            {
                self.open_thread(instance);
            } else if let Some(client) = self.client.clone() {
                self.job = Some(tokio::spawn(async move {
                    let result = client
                        .get::<Instance>(&format!("instances/{id}"))
                        .await
                        .and_then(|instance| {
                            anyhow::ensure!(instance.id == id, "Hangar returned another thread");
                            Ok(instance)
                        });
                    Ok(Reply::Initial(Box::new(InitialThread {
                        result,
                        fallback,
                        explicit: explicit.is_some(),
                    })))
                }));
            }
        } else if let Some(instance) = fallback {
            self.open_thread(instance);
        }
    }

    fn active_turn(&self) -> bool {
        self.coding
            .as_ref()
            .and_then(|s| s.turn.as_ref())
            .is_some_and(|turn| matches!(turn.state.as_str(), "pending" | "running"))
    }

    fn apply_coding(&mut self, state: CodingState) {
        let focus_new_editor = self.coding.is_none()
            && self.draft().is_none()
            && self.rail.is_none()
            && self.form.is_none();
        let previous = self.coding.as_ref().and_then(|s| s.turn.as_ref());
        let latest = state.turn.as_ref();
        let changed = latest.is_some_and(|turn| {
            previous.is_none_or(|old| {
                old.request_id != turn.request_id
                    || old.output_entry_id != turn.output_entry_id
                    || (matches!(old.state.as_str(), "pending" | "running")
                        && !matches!(turn.state.as_str(), "pending" | "running"))
            })
        });
        if changed
            && self
                .transcript
                .as_ref()
                .is_none_or(|w| w.next_cursor.is_none())
        {
            self.live.refresh_history = true;
        }
        if let Some(receipt) = latest
            && let Some(scope) = self.scope()
            && self
                .drafts
                .get(&scope)
                .and_then(|draft| draft.pending.as_ref())
                .is_some_and(|pending| pending.request_id.to_string() == receipt.request_id)
        {
            self.drafts.remove(&scope);
            self.error = None;
        }
        self.coding = Some(state);
        self.sync_managed();
        if focus_new_editor && self.can_send() {
            self.compose();
        }
        self.refresh_timeline();
        if changed
            && matches!(self.managed.target, Some(Target::Task(_)))
            && !self.managed.loading()
        {
            self.managed
                .load(&self.formation_settings, PageMove::Current);
        }
    }

    fn on_live_update(&mut self, update: Update) {
        match update {
            Update::Snapshot(snapshot) => {
                self.live.connected = true;
                self.live.unavailable = None;
                let turn = snapshot.state.turn.as_ref();
                let previous = self.coding.as_ref().and_then(|s| s.turn.as_ref());
                let preserve = turn.zip(previous).is_some_and(|(turn, old)| {
                    turn.request_id == old.request_id
                        && turn.output_entry_id.as_deref().is_some_and(|id| {
                            self.transcript.as_ref().is_none_or(|w| !w.contains(id))
                        })
                });
                if !snapshot.text.is_empty() || !preserve {
                    self.live.text = snapshot.text;
                }
                let work_changed = self.live.work != snapshot.work;
                if snapshot.work.is_some() || !preserve {
                    self.live.work = snapshot.work;
                }
                self.apply_coding(snapshot.state);
                if work_changed {
                    self.refresh_open_work();
                }
                if self
                    .current()
                    .is_none_or(|instance| instance.status != "provisioning")
                {
                    self.poll_at = None;
                }
            }
            Update::Disconnected(error) => {
                self.live.connected = false;
                self.live.unavailable = Some(error);
                if let Some(state) = &mut self.coding {
                    state.actions.clear();
                }
                if self.poll_at.is_none() {
                    self.poll_at = Some(Instant::now());
                }
                self.refresh_timeline();
            }
        }
    }

    fn connection_form(&mut self) {
        if self.write.is_some() {
            return;
        }
        self.form_mode = FormMode::Connection;
        self.form = Some(Form::new(
            "Hangar connection",
            [
                (
                    "HTTPS API base".into(),
                    self.settings.url.clone().unwrap_or_default(),
                ),
                (
                    "CA certificate (optional)".into(),
                    self.settings
                        .ca_file
                        .as_ref()
                        .map_or_else(String::new, |path| path.to_string_lossy().into_owned()),
                ),
            ],
            "Save and connect",
        ));
    }

    fn save_preferences(&mut self) {
        if let Err(error) = profile::save(&self.prefs, &self.profile, Service::Hangar, &self.saved)
        {
            self.error = Some(error.to_string());
        }
    }

    fn form_action(&mut self, action: FormAction, column: usize, width: usize) {
        let Some(form) = &mut self.form else {
            return;
        };
        if let Some(editor) = &mut self.model_settings {
            if self.write.is_some() {
                return;
            }
            match action {
                FormAction::Focus(index) if index < 2 && editor.pending.is_none() => {
                    form.focus = index;
                    editor.picker.cycle(index == 0, 1);
                    editor.picker.update(form, 0);
                }
                FormAction::Cancel => {
                    self.model_settings = None;
                    self.form = None;
                }
                FormAction::Submit => {
                    let Some(client) = self.client.clone() else {
                        return;
                    };
                    let Some(command) = editor.command() else {
                        return;
                    };
                    self.error = None;
                    self.write = Some(tokio::spawn(async move {
                        WriteReply::Settings(command.send(&client).await)
                    }));
                }
                _ => {}
            }
            return;
        }
        if matches!(self.form_mode, FormMode::Creation) {
            let Some(creation) = &mut self.creation else {
                return;
            };
            if self.write.is_some() {
                return;
            }
            match action {
                FormAction::Focus(index) if (2..7).contains(&index) => {
                    form.focus = index;
                    if creation.pending.is_none() {
                        creation.cycle(form, 1);
                    }
                }
                FormAction::Focus(index) => form.click(index, column, width),
                FormAction::Cancel if creation.pending.is_none() => {
                    self.form = None;
                    self.creation = None;
                }
                FormAction::Cancel => {
                    self.error =
                        Some("Creation outcome unknown · Create retries the same request".into());
                }
                FormAction::Submit => {
                    let Some(client) = self.client.clone() else {
                        return;
                    };
                    if creation.pending.is_none() {
                        match creation.draft(form) {
                            Ok(draft) => creation.pending = Some((Uuid::new_v4(), draft)),
                            Err(error) => {
                                self.error = Some(error.to_string());
                                return;
                            }
                        }
                    }
                    let (key, draft) = creation.pending.clone().expect("pending creation");
                    self.error = None;
                    self.write = Some(tokio::spawn(async move {
                        WriteReply::Created(draft.create(&client, key).await)
                    }));
                }
            }
            return;
        }
        match action {
            FormAction::Focus(index) => form.click(index, column, width),
            FormAction::Cancel => self.form = None,
            FormAction::Submit if matches!(self.form_mode, FormMode::Attachment) => {
                let path = PathBuf::from(form.fields[0].1.text());
                let Some(scope) = self.scope() else { return };
                let Some(url) = self.file_store.url.clone() else {
                    return;
                };
                let ca = self.file_store.ca_file.clone();
                self.form = None;
                self.error = None;
                self.write = Some(tokio::spawn(async move {
                    let result = async {
                        let client = ServiceClient::new(&url, Service::FileStore, ca.as_deref())?;
                        client.connect().await?;
                        upload(&client, &path).await
                    }
                    .await;
                    WriteReply::Attached(scope, result)
                }));
            }
            FormAction::Submit => {
                let values = form.values();
                let url = values[0].trim();
                let ca = (!values[1].trim().is_empty()).then(|| PathBuf::from(values[1].trim()));
                if let Err(error) = ServiceClient::new(url, Service::Hangar, ca.as_deref()) {
                    self.error = Some(error.to_string());
                    return;
                }
                self.settings.url = Some(url.to_owned());
                self.settings.ca_file = ca;
                self.saved.url = self.settings.url.clone();
                self.saved.ca_file = self.settings.ca_file.clone();
                self.form = None;
                self.connect();
                self.save_preferences();
            }
        }
    }

    fn enter(&mut self) {
        if let Some(instance) = self
            .selection
            .selected()
            .and_then(|index| self.fleet.as_ref()?.items.get(index))
            .cloned()
        {
            self.open_thread(instance);
        }
    }

    fn remember_reader(&mut self) {
        if self.reading
            && let Some(scope) = self.scope()
        {
            let height = self.detail_rows.max(1);
            if self.transcript.is_some() {
                if self.transcript_cursor.is_some()
                    || self.reader.visible(height + 1).count() > height
                {
                    self.reader_positions.insert(
                        scope,
                        ReaderPosition {
                            cursor: self.transcript_cursor.clone(),
                            anchor: self.reader.anchor(),
                        },
                    );
                } else {
                    self.reader_positions.remove(&scope);
                }
            }
        }
    }

    fn open_thread(&mut self, instance: Instance) {
        if self.reading
            && self
                .current()
                .is_some_and(|current| current.id == instance.id)
        {
            self.rail = None;
            self.compose();
            return;
        }
        self.stop_read();
        self.remember_reader();
        self.clear_thread();
        self.reading = true;
        self.rail = None;
        let id = instance.id.clone();
        self.inspected = Some(instance);
        self.sync_managed();
        if let Some(index) = self
            .fleet
            .as_ref()
            .and_then(|page| page.items.iter().position(|item| item.id == id))
        {
            self.selection.select(Some(index));
        }
        self.compose();
        if self.current().is_some_and(|item| item.status != "ended")
            && let Ok(id) = id.parse()
            && let Err(error) = LastThread::new(&self.prefs, &self.endpoint_identity).save(id)
        {
            self.error = Some(error.to_string());
        }
        if self.coding_enabled {
            if let Some((client, current)) = self.client.clone().zip(self.current()) {
                self.live.open(client, current.id.clone());
            }
            self.poll_at = Some(Instant::now());
        }
        self.transcript = None;
        self.transcript_cursor = None;
        self.reader = Reader::default();
        self.reader.wrap_words();
        self.pending_end = false;
        self.timeline = Timeline::default();
        self.load_transcript(Direction::First);
    }

    fn select(&mut self, delta: isize) {
        if let Some(page) = &self.fleet
            && !page.items.is_empty()
        {
            let index = self.selection.selected().unwrap_or(0);
            self.selection.select(Some(
                index.saturating_add_signed(delta).min(page.items.len() - 1),
            ));
        }
    }

    fn toggle_threads(&mut self) {
        if let Some(was_composing) = self.rail.take() {
            self.composing = was_composing;
            return;
        }
        self.rail = Some(self.composing);
        self.composing = false;
        if let Some(id) = self.current().map(|item| item.id.clone())
            && let Some(index) = self
                .fleet
                .as_ref()
                .and_then(|page| page.items.iter().position(|item| item.id == id))
        {
            self.selection.select(Some(index));
        }
    }

    fn change_theme(&mut self, theme: &'static str) {
        if let Some(picker) = self.theme_picker.take()
            && picker.from_command
            && let Some(draft) = self.draft_mut()
        {
            draft.text = wingman_terminal::textarea::TextArea::new(String::new());
        }
        self.settings.theme = theme.into();
        self.saved.theme = self.settings.theme.clone();
        self.save_preferences();
    }

    fn commands(&self) -> Vec<(&'static str, Action)> {
        let mut commands = vec![
            ("Threads", Action::Rail),
            ("New thread", Action::Create),
            ("Theme", Action::Theme),
        ];
        if self.reading {
            if self.file_store.url.is_some()
                && (self.can_send() || self.managed.attachments_enabled())
                && self.draft().is_none_or(|draft| draft.pending.is_none())
            {
                commands.push(("Attach file", Action::Attach));
            }
            if self.model_settings_available() {
                commands.push(("Model and reasoning", Action::Settings));
            }
            if let Some(state) = &self.coding
                && let Some(turn) = &state.turn
            {
                if self.has_action("steer") {
                    commands.push((
                        "Steer turn",
                        Action::Control(Control::Steer, turn.request_id.clone()),
                    ));
                }
                if self.has_action("interrupt") {
                    commands.push((
                        "Interrupt turn",
                        Action::Control(Control::Interrupt, turn.request_id.clone()),
                    ));
                }
                if !state.requests.is_empty() {
                    commands.push(("Turn requests", Action::Decisions(turn.request_id.clone())));
                }
            }
            if let Some(target) = &self.managed.target {
                commands.push(("Formation work", Action::Manage(target.clone())));
            }
            if self
                .scope()
                .is_some_and(|scope| self.pending_control.contains_key(&scope))
            {
                commands.push(("Retry turn control", Action::RetryControl));
            }
            commands.push(("Prepared input", Action::Prepared));
        }
        commands.extend([
            (
                if self.history {
                    "Open threads"
                } else {
                    "Ended threads"
                },
                Action::History,
            ),
            ("Refresh", Action::Refresh),
            ("Connection", Action::Connection),
            ("Keyboard shortcuts", Action::Help),
        ]);
        commands
    }

    fn action(&mut self, action: Action, column: usize, width: usize) {
        let menu = self.menu.take();
        match action {
            Action::Menu => self.menu = if menu.is_some() { None } else { Some(0) },
            Action::MenuItem(index) => {
                if let Some((_, command)) = self.commands().get(index).cloned() {
                    self.action(command, 0, 0);
                }
            }
            Action::History => {
                self.history = !self.history;
                self.fleet = None;
                self.selection = ListState::default();
                if self.rail.is_none() {
                    self.toggle_threads();
                }
                self.fleet(Direction::First);
            }
            Action::Connection => self.connection_form(),
            Action::Theme => {
                self.theme_picker = Some(ThemePicker::new(&self.settings.theme, false))
            }
            Action::ChooseTheme(theme) => self.change_theme(theme),
            Action::Prepared => {
                self.prepared = !self.prepared;
                self.refresh_timeline();
            }
            Action::Refresh if self.client.is_none() => self.connect(),
            Action::Refresh if self.reading => {
                if self.coding_enabled {
                    self.poll_at = Some(Instant::now());
                }
                self.load_transcript(Direction::First);
                self.managed
                    .load(&self.formation_settings, PageMove::Current);
            }
            Action::Refresh => self.fleet(Direction::First),
            Action::Help => self.help = !self.help,
            Action::Navigate(id) => {
                let index = self
                    .fleet
                    .as_ref()
                    .and_then(|p| p.items.iter().position(|i| i.id == id));
                if let Some(index) = index {
                    self.selection.select(Some(index));
                    self.enter();
                }
            }
            Action::Create => self.create_form(),
            Action::Compose => self.compose(),
            Action::Send => self.send(),
            Action::Attach => self.attach(),
            Action::Rail => self.toggle_threads(),
            Action::Disclose(key) => self.toggle_disclosure(key),
            Action::Settings => self.model_settings_form(),
            Action::Control(control, id) => self.control_dialog(control, Some(&id)),
            Action::Decisions(id) => self.decisions_dialog(Some(&id)),
            Action::RetryControl => self.retry_control(),
            Action::LiveForm(action) => self.live_form_action(action, column, width),
            Action::Manage(target) => self.open_managed(Some(&target)),
            Action::ManagedForm(action) => self.managed_form_action(action, column, width),
            Action::Form(action) => self.form_action(action, column, width),
        }
    }

    fn key(&mut self, key: KeyEvent) -> bool {
        if key.modifiers == KeyModifiers::CONTROL && key.code == KeyCode::Char('c') {
            return false;
        }
        if let Some(picker) = &mut self.theme_picker {
            match key.code {
                KeyCode::Esc => self.theme_picker = None,
                KeyCode::Enter => {
                    if let Some(theme) = picker.selected() {
                        self.change_theme(theme);
                    }
                }
                _ => picker.key(key),
            }
            return true;
        }
        if let Some(selection) = self.menu {
            let last = self.commands().len().saturating_sub(1);
            let selection = selection.min(last);
            match key.code {
                KeyCode::Esc => self.menu = None,
                KeyCode::Up | KeyCode::Char('k') => self.menu = Some(selection.saturating_sub(1)),
                KeyCode::Down | KeyCode::Char('j') => self.menu = Some((selection + 1).min(last)),
                KeyCode::Home => self.menu = Some(0),
                KeyCode::End => self.menu = Some(last),
                KeyCode::Enter => self.action(Action::MenuItem(selection), 0, 0),
                KeyCode::Char('p') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                    self.menu = None
                }
                _ => {}
            }
            return true;
        }
        if self.managed.dialog.is_some() {
            self.managed_key(key);
            return true;
        }
        if let Some(dialog) = &mut self.live_dialog {
            if let Some(action) = dialog.key(key) {
                self.live_form_action(action, 0, 0);
            }
            return true;
        }
        if let Some(form) = &mut self.form {
            if let Some(editor) = &mut self.model_settings {
                if self.write.is_some() {
                    return true;
                }
                if editor.pending.is_some() {
                    match key.code {
                        KeyCode::Enter => self.form_action(FormAction::Submit, 0, 0),
                        KeyCode::Esc => self.form_action(FormAction::Cancel, 0, 0),
                        _ => {}
                    }
                } else {
                    let handled =
                        form.focus < 2 && direct::picker_key(&mut editor.picker, form, 0, key);
                    if !handled && let Some(action) = form.key(key) {
                        self.form_action(action, 0, 0);
                    }
                }
                return true;
            }
            if let Some(creation) = &mut self.creation {
                if self.write.is_some() {
                    return true;
                }
                if key.code == KeyCode::Esc {
                    self.form_action(FormAction::Cancel, 0, 0);
                    return true;
                }
                if creation.pending.is_some() {
                    if key.code == KeyCode::Enter {
                        self.form_action(FormAction::Submit, 0, 0);
                    }
                    return true;
                }
                if (2..7).contains(&form.focus) {
                    match key.code {
                        KeyCode::Left | KeyCode::Up => creation.cycle(form, -1),
                        KeyCode::Right | KeyCode::Down | KeyCode::Char(' ') => {
                            creation.cycle(form, 1)
                        }
                        KeyCode::Enter | KeyCode::Tab | KeyCode::BackTab => {
                            form.key(key);
                        }
                        _ if form.focus == 5 => {
                            direct::picker_key(&mut creation.model, form, 5, key);
                        }
                        _ => {}
                    }
                    return true;
                }
            }
            if let Some(action) = form.key(key) {
                self.form_action(action, 0, 0);
            }
            return true;
        }
        if self.help {
            self.help = false;
            return true;
        }
        if key.modifiers == KeyModifiers::CONTROL && key.code == KeyCode::Char('p') {
            self.action(Action::Menu, 0, 0);
            return true;
        }
        if self.rail.is_some() {
            match key.code {
                KeyCode::Esc | KeyCode::Left => self.toggle_threads(),
                KeyCode::Up | KeyCode::Char('k') => self.select(-1),
                KeyCode::Down | KeyCode::Char('j') => self.select(1),
                KeyCode::Enter | KeyCode::Right => self.enter(),
                KeyCode::Home => self.select(isize::MIN),
                KeyCode::End => self.select(isize::MAX),
                KeyCode::PageUp | KeyCode::Char('[') => self.fleet(Direction::Previous),
                KeyCode::PageDown | KeyCode::Char(']') => self.fleet(Direction::Next),
                KeyCode::Char('n') => self.create_form(),
                KeyCode::Char('h') => self.action(Action::History, 0, 0),
                _ => {}
            }
            return true;
        }
        if key.modifiers == KeyModifiers::CONTROL && key.code == KeyCode::Char('s') {
            if self.composing
                && self.draft().is_some_and(|draft| {
                    draft.text.text() == "/theme"
                        && draft.attachments.is_empty()
                        && draft.pending.is_none()
                })
            {
                self.theme_picker = Some(ThemePicker::new(&self.settings.theme, true));
            } else {
                self.send();
            }
            return true;
        }
        if self.composing {
            match key.code {
                KeyCode::Esc | KeyCode::Tab => self.composing = false,
                _ => {
                    if let Some(draft) = self.draft_mut()
                        && draft.pending.is_none()
                    {
                        draft.text.key(key);
                    }
                }
            }
            return true;
        }
        let height = self.detail_rows.max(1);
        match key.code {
            KeyCode::Char('q') => return false,
            KeyCode::Char('m') => self.action(Action::Menu, 0, 0),
            KeyCode::Char('?') => self.action(Action::Help, 0, 0),
            KeyCode::Char('c') => self.action(Action::Connection, 0, 0),
            KeyCode::Char('t') => self.action(Action::Theme, 0, 0),
            KeyCode::Char('h') => self.action(Action::History, 0, 0),
            KeyCode::Char('n') => self.action(Action::Create, 0, 0),
            KeyCode::Char('i') if self.reading => self.action(Action::Compose, 0, 0),
            KeyCode::Char('a') if self.reading => self.action(Action::Attach, 0, 0),
            KeyCode::Char('o') if self.reading => self.action(Action::Settings, 0, 0),
            KeyCode::Char('s') if self.reading => self.control_dialog(Control::Steer, None),
            KeyCode::Char('b') if self.reading => self.control_dialog(Control::Interrupt, None),
            KeyCode::Char('d') if self.reading => self.decisions_dialog(None),
            KeyCode::Char('u') if self.reading => self.action(Action::RetryControl, 0, 0),
            KeyCode::Char('w') if self.reading => self.open_managed(None),
            KeyCode::Char('x') if self.reading => {
                if let Some(scope) = self.scope()
                    && let Some(draft) = self.drafts.get_mut(&scope)
                    && draft.pending.is_none()
                {
                    draft.attachments.pop();
                }
            }
            KeyCode::Char('p') if self.reading => self.action(Action::Prepared, 0, 0),
            KeyCode::Char('l') if self.reading => self.action(Action::Rail, 0, 0),
            KeyCode::Tab | KeyCode::BackTab if self.reading => {
                self.select_disclosure(key.code == KeyCode::BackTab)
            }
            KeyCode::Enter | KeyCode::Char(' ') if self.reading => {
                if self.timeline.selected.is_none() {
                    self.select_disclosure(false);
                }
                if let Some(key) = self.timeline.selected.clone() {
                    self.toggle_disclosure(key);
                }
            }
            KeyCode::Esc | KeyCode::Left if self.reading => self.toggle_threads(),
            KeyCode::Char('r') => self.action(Action::Refresh, 0, 0),
            KeyCode::Enter | KeyCode::Right | KeyCode::Tab if !self.reading => self.enter(),
            KeyCode::Up | KeyCode::Char('k') if self.reading => self.reader.scroll(-1, height),
            KeyCode::Down | KeyCode::Char('j') if self.reading => self.reader.scroll(1, height),
            KeyCode::Up | KeyCode::Char('k') => self.select(-1),
            KeyCode::Down | KeyCode::Char('j') => self.select(1),
            KeyCode::PageUp if self.reading => self.reader.scroll(-(height as isize), height),
            KeyCode::PageDown if self.reading => self.reader.scroll(height as isize, height),
            KeyCode::Home if self.reading => self.reader.start(),
            KeyCode::End if self.reading => {
                self.timeline.selected = None;
                if self
                    .transcript
                    .as_ref()
                    .is_some_and(|page| page.next_cursor.is_some())
                {
                    self.load_transcript(Direction::First);
                }
                self.reader.end(height);
            }
            KeyCode::Home => self.select(isize::MIN),
            KeyCode::End => self.select(isize::MAX),
            KeyCode::Char('[') if self.reading => self.load_transcript(Direction::Previous),
            KeyCode::Char(']') if self.reading => self.load_transcript(Direction::Next),
            KeyCode::PageUp | KeyCode::Char('[') => self.fleet(Direction::Previous),
            KeyCode::PageDown | KeyCode::Char(']') => self.fleet(Direction::Next),
            _ => {}
        }
        true
    }
}

async fn run(args: Options) -> Result<()> {
    let mut app = App::new(args)?;
    app.connect();
    let mut terminal = TerminalSession::enter(app.settings.mouse)?;
    let mut events = EventStream::new();
    let mut pointer = Pointer::<Action>::default();
    let depth = ColorDepth::detect();
    let mut suspend =
        tokio::signal::unix::signal(tokio::signal::unix::SignalKind::from_raw(SUSPEND_SIGNAL))?;
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    loop {
        if app.reading && app.job.is_none() && app.live.refresh_history {
            app.live.refresh_history = false;
            if app
                .transcript
                .as_ref()
                .is_none_or(|window| window.next_cursor.is_none())
            {
                app.load_transcript(Direction::First);
            }
        }
        let theme = app
            .theme_picker
            .as_ref()
            .and_then(ThemePicker::selected)
            .unwrap_or(&app.settings.theme);
        let palette = view::SessionPalette::new(theme, depth)?;
        terminal
            .screen
            .draw(|frame| view::draw(frame, &mut app, palette))?;
        tokio::select! {
            update = async {
                let updates = app.live.updates.as_mut().expect("event stream receiver");
                updates.changed().await.map(|()| updates.borrow_and_update().clone())
            }, if app.live.updates.is_some() => {
                match update {
                    Ok(Some(update)) => app.on_live_update(update),
                    Ok(None) => {}
                    Err(_) => app.live.updates = None,
                }
            }
            result = async { app.job.as_mut().expect("pending read").await }, if app.job.is_some() => {
                app.job = None;
                app.reply(result.map_err(|e| anyhow!(e)).and_then(|r| r));
            }
            result = async { app.timeline.load.as_mut().expect("pending work read").await },
                if app.timeline.load.is_some() => {
                    app.timeline.load = None;
                    if let Ok((request, result)) = result {
                        app.update_work(request, result);
                    }
                }
            result = async { app.managed.job.as_mut().expect("pending Formation read").await },
                if app.managed.job.is_some() => {
                    app.managed.job = None;
                    app.managed_loaded(result.map_err(|e| anyhow!(e)).and_then(|r| r));
                }
            _ = async { tokio::time::sleep_until(app.managed.due.expect("scheduled Formation read")).await },
                if app.managed.due.is_some() => app.managed.load(&app.formation_settings, PageMove::Current),
            result = async { app.write.as_mut().expect("pending command").await }, if app.write.is_some() => {
                app.write = None;
                match result {
                    Ok(reply) => app.write_reply(reply),
                    Err(error) => app.error = Some(error.to_string()),
                }
            }
            _ = async { tokio::time::sleep_until(app.poll_at.expect("scheduled read")).await },
                if app.job.is_none() && app.poll_at.is_some() && app.form.is_none() => app.poll_thread(),
            _ = terminate.recv() => break,
            _ = suspend.recv() => {
                drop(events);
                pointer.clear();
                terminal.suspend_process()?;
                events = EventStream::new();
            }
            event = events.next() => {
                let Some(event) = event.transpose()? else { break };
                match event {
                    Event::Key(key) if key.kind != KeyEventKind::Release => {
                        if key.modifiers == KeyModifiers::CONTROL && key.code == KeyCode::Char('z') {
                            drop(events);
                            pointer.clear();
                            terminal.suspend_process()?;
                            events = EventStream::new();
                        } else if !app.key(key) {
                            break;
                        }
                    }
                    Event::Paste(text) => {
                        if let Some(picker) = &mut app.theme_picker {
                            picker.paste(&text);
                        } else if let Some(dialog) = &mut app.managed.dialog {
                            if dialog.accepts_text() {
                                dialog.form.paste(&text);
                            }
                        } else if let Some(dialog) = &mut app.live_dialog {
                            dialog.paste(&text);
                        } else if let Some(form) = &mut app.form {
                            let editable = !matches!(app.form_mode, FormMode::Creation)
                                || (form.focus < 2 && app.creation.as_ref().is_some_and(|c| c.pending.is_none()));
                            if editable {
                                form.paste(&text);
                            }
                        } else if app.composing
                            && let Some(draft) = app.draft_mut()
                            && draft.pending.is_none()
                        {
                            draft.text.insert(&text);
                        }
                    }
                    Event::Resize(_, _) => pointer.clear(),
                    Event::Mouse(mouse) => {
                        let position = Position::new(mouse.column, mouse.row);
                        match mouse.kind {
                            MouseEventKind::Down(MouseButton::Left) => pointer.press(position, &app.targets),
                            MouseEventKind::Up(MouseButton::Left) => {
                                if let Some(action) = pointer.release(position, &app.targets) {
                                    let target = app.targets.iter().find(|t| t.area.contains(position));
                                    let (column, width) = target.map_or((0, 0), |t| {
                                        ((position.x - t.area.x).into(), t.area.width.into())
                                    });
                                    app.action(action, column, width);
                                }
                            }
                            MouseEventKind::ScrollUp | MouseEventKind::ScrollDown if app.form.is_none() && !app.help => {
                                let delta = if mouse.kind == MouseEventKind::ScrollUp { -1 } else { 1 };
                                let over_fleet = app.targets.iter().any(|t| {
                                    t.area.contains(position) && matches!(t.action, Action::Navigate(_))
                                });
                                if app.rail.is_some() && over_fleet {
                                    app.select(delta);
                                } else if app.reading && app.theme_picker.is_none() && app.menu.is_none() {
                                    app.reader.scroll(delta * 3, app.detail_rows);
                                }
                            }
                            _ => {}
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    app.stop_read();
    app.live.close();
    app.managed.clear();
    Ok(())
}

#[tokio::main]
async fn main() {
    let args = Options::parse();
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("wingman-coding requires an interactive terminal");
        std::process::exit(2);
    }
    if let Err(error) = run(args).await {
        eprintln!("{}", inert(&format!("{error:#}")));
        std::process::exit(1);
    }
}
