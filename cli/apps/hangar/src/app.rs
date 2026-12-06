//! Hangar input stays local while versioned HTTPS reads run in cancellable jobs.

use crate::directory::{Collection, Directory};
use crate::model::{Conversation, Record};
use crate::{catalog, command, config, directory, membership, transcript, view};

mod catalog_ui;
mod config_ui;
use anyhow::{Result, bail};
use crossterm::event::{
    Event, EventStream, KeyCode, KeyEvent, KeyEventKind, KeyModifiers, MouseButton, MouseEventKind,
};
use futures_util::StreamExt;
use ratatui::layout::{Position, Rect};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::time::{Duration, Instant};
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::Arguments;
use wingman_terminal::api::{ApiFailure, Meta, ServiceClient};
use wingman_terminal::form::{Form, FormAction};
use wingman_terminal::operator::Commander;
use wingman_terminal::profile::{self, ConnectionSettings, Service};
use wingman_terminal::reader::Reader;
use wingman_terminal::shell::{HitTarget, Pointer};
use wingman_terminal::terminal::TerminalSession;
use wingman_terminal::theme::{ColorDepth, Palette};

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Menu,
    Actions,
    Navigate(usize),
    Select(String),
    Open,
    Back,
    Next,
    Previous,
    First,
    Refresh,
    Help,
    Quit,
    Filter,
    Connection,
    SaveConnection,
    FocusList,
    FocusDetail,
    Instances(String),
    Conversation(String, Option<u64>, Option<u64>),
    Latest,
    PreviousEntry,
    NextEntry,
    AddNode,
    RemoveNode,
    Membership(membership::Action),
    CatalogOpen(catalog::Mode),
    Catalog(catalog::Action),
    Configuration(config::Action),
    MetricDrill(String),
    Edit(FormAction),
}

enum IoKind {
    Connected(Box<Result<(ServiceClient, Meta)>>),
    Commander(u64, Box<Result<Commander>>),
}
struct IoReply {
    epoch: u64,
    result: IoKind,
}

#[derive(Clone, Copy)]
pub enum FormKind {
    Connection,
    Filters,
    Quit,
    NodeTarget,
    CatalogValue(usize),
    DiscardCatalog,
    ConfigValue,
    ConfigDeparture,
}

struct Senders {
    io_sender: mpsc::Sender<IoReply>,
    directory_sender: mpsc::Sender<directory::Reply>,
    transcript_sender: mpsc::Sender<transcript::Reply>,
    membership_sender: mpsc::Sender<membership::Reply>,
    command_sender: mpsc::Sender<command::Reply>,
    catalog_sender: mpsc::Sender<catalog::Reply>,
    config_sender: mpsc::Sender<config::Reply>,
}

pub struct App {
    pub client: Option<ServiceClient>,
    pub meta: Option<Meta>,
    pub settings: ConnectionSettings,
    pub profile_name: String,
    pub profile_path: PathBuf,
    pub section: usize,
    pub navigation: bool,
    pub nav_selected: usize,
    pub keyboard_focus: Option<Action>,
    pub help: bool,
    pub palette: Option<usize>,
    pub directories: BTreeMap<Collection, Directory>,
    pub detail: Option<Record>,
    pub detail_focus: bool,
    pub detail_reader: Reader,
    pub transcript: transcript::Transcript,
    pub reading: bool,
    pub search_hits: Option<(Conversation, usize)>,
    pub membership: Option<membership::Membership>,
    pub catalog: Option<catalog::Catalog>,
    pub command: command::Command,
    pub form: Option<Form>,
    pub form_kind: FormKind,
    pub status: String,
    pub error: Option<String>,
    pub configuration: config::State,
    pub commander: Option<Commander>,
    pub loading: bool,
    pub dirty: bool,
    pub quit: bool,
    pub hits: Vec<HitTarget<Action>>,
    pub pointer: Pointer<Action>,
    pub list_area: Rect,
    pub detail_area: Rect,
    epoch: u64,
    io_job: Option<JoinHandle<()>>,
    operator_job: Option<JoinHandle<()>>,
    operator_generation: u64,
    io_sender: mpsc::Sender<IoReply>,
    directory_sender: mpsc::Sender<directory::Reply>,
    transcript_sender: mpsc::Sender<transcript::Reply>,
    retry_at: Option<Instant>,
    retry_delay: Duration,
    suspended_form: Option<(FormKind, Form)>,
    dialog_serial: u64,
    membership_sender: mpsc::Sender<membership::Reply>,
    command_sender: mpsc::Sender<command::Reply>,
    catalog_sender: mpsc::Sender<catalog::Reply>,
    config_sender: mpsc::Sender<config::Reply>,
    config_departure: Option<Action>,
}

impl App {
    fn new(arguments: Arguments, senders: Senders) -> Result<Self> {
        let Senders {
            io_sender,
            directory_sender,
            transcript_sender,
            membership_sender,
            command_sender,
            catalog_sender,
            config_sender,
        } = senders;
        let profile_path = arguments
            .config
            .map(Ok)
            .unwrap_or_else(profile::default_path)?;
        let mut settings = profile::load(&profile_path, &arguments.profile, Service::Hangar)?;
        settings.url = profile::resolve_endpoint(
            arguments.url.as_deref(),
            std::env::var(Service::Hangar.environment_key())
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
            profile_name: arguments.profile,
            profile_path,
            section: 0,
            navigation: false,
            nav_selected: 0,
            keyboard_focus: None,
            help: false,
            palette: None,
            directories: Collection::ALL
                .into_iter()
                .map(|collection| (collection, Directory::new(collection)))
                .collect(),
            detail: None,
            detail_focus: false,
            detail_reader: Reader::default(),
            transcript: Default::default(),
            reading: false,
            search_hits: None,
            membership: None,
            catalog: None,
            command: command::Command::default(),
            form: None,
            form_kind: FormKind::Connection,
            status: "Connecting…".into(),
            error: None,
            configuration: config::State::default(),
            commander: None,
            loading: false,
            dirty: true,
            quit: false,
            hits: vec![],
            pointer: Default::default(),
            list_area: Rect::default(),
            detail_area: Rect::default(),
            epoch: 0,
            io_job: None,
            operator_job: None,
            operator_generation: 0,
            io_sender,
            directory_sender,
            transcript_sender,
            retry_at: None,
            retry_delay: Duration::from_secs(1),
            suspended_form: None,
            dialog_serial: 0,
            membership_sender,
            command_sender,
            catalog_sender,
            config_sender,
            config_departure: None,
        };
        if app.settings.url.is_some() {
            app.connect(false);
        } else {
            app.section = 7;
            app.open_connection();
        }
        Ok(app)
    }

    pub fn collection(&self) -> Option<Collection> {
        Collection::ALL.get(self.section).copied()
    }
    pub fn directory(&self) -> Option<&Directory> {
        self.directories.get(&self.collection()?)
    }

    fn connect(&mut self, retain: bool) {
        self.epoch += 1;
        self.operator_generation += 1;
        if let Some(job) = self.io_job.take() {
            job.abort();
        }
        if let Some(job) = self.operator_job.take() {
            job.abort();
        }
        for directory in self.directories.values_mut() {
            if retain {
                directory.cancel();
            } else {
                directory.reset();
            }
        }
        if !retain {
            self.detail = None;
            self.reading = false;
            self.transcript.reset();
            self.search_hits = None;
            self.configuration.reset();
            self.commander = None;
            self.meta = None;
        }
        self.configuration.cancel_read();
        self.client = None;
        self.retry_at = None;
        self.error = None;
        let Some(url) = self.settings.url.as_deref() else {
            self.open_connection();
            return;
        };
        let client =
            match ServiceClient::new(url, Service::Hangar, self.settings.ca_file.as_deref()) {
                Ok(client) => client,
                Err(error) => {
                    self.error = Some(format!("{error:#}"));
                    self.section = 7;
                    self.dirty = true;
                    return;
                }
            };
        self.loading = true;
        self.status = "Connecting to Hangar…".into();
        let (epoch, sender) = (self.epoch, self.io_sender.clone());
        self.io_job = Some(tokio::spawn(async move {
            let result = client.connect().await.map(|meta| (client, meta));
            let _ = sender
                .send(IoReply {
                    epoch,
                    result: IoKind::Connected(Box::new(result)),
                })
                .await;
        }));
        self.dirty = true;
    }

    fn retry_later(&mut self) {
        if self.retry_at.is_none() {
            self.retry_at = Some(Instant::now() + self.retry_delay);
            self.retry_delay = (self.retry_delay * 2).min(Duration::from_secs(30));
        }
    }

    fn io_reply(&mut self, reply: IoReply) {
        if reply.epoch != self.epoch {
            return;
        }
        if matches!(&reply.result, IoKind::Commander(generation, _) if *generation != self.operator_generation)
        {
            return;
        }
        self.loading = false;
        match reply.result {
            IoKind::Connected(result) => match *result {
                Ok((client, meta)) => {
                    if self
                        .meta
                        .as_ref()
                        .is_some_and(|previous| previous.deployment.id != meta.deployment.id)
                    {
                        if self.configuration.locked() {
                            self.error = Some("The endpoint now reports a different deployment. The original Config draft and command are retained.".into());
                            self.dirty = true;
                            return;
                        }
                        self.configuration.reset();
                        for directory in self.directories.values_mut() {
                            directory.reset();
                        }
                        self.detail = None;
                        self.reading = false;
                        self.transcript.reset();
                    }
                    self.client = Some(client);
                    self.meta = Some(meta);
                    self.error = None;
                    self.retry_at = None;
                    self.retry_delay = Duration::from_secs(1);
                    if self.section == 7 {
                        self.section = 0;
                    }
                    self.keyboard_focus = None;
                    self.status = "Connected · m Menu · / Filter · Enter Open · ? Help".into();
                    self.refresh(false);
                }
                Err(error) => {
                    if retryable(&error) {
                        self.retry_later();
                    }
                    self.error = Some(format!("{error:#}"));
                    if self.meta.is_none() {
                        self.section = 7;
                    }
                }
            },
            IoKind::Commander(_, result) => match *result {
                Ok(commander) => {
                    self.commander = Some(commander);
                    self.error = None;
                    self.retry_at = None;
                    self.retry_delay = Duration::from_secs(1);
                }
                Err(error) => {
                    if retryable(&error) {
                        self.retry_later();
                    }
                    self.error = Some(format!("{error:#}"));
                }
            },
        }
        self.pointer.clear();
        self.dirty = true;
    }

    pub fn refresh(&mut self, cached: bool) {
        let Some(client) = self.client.clone() else {
            return;
        };
        if self.reading {
            self.transcript
                .refresh(client, self.transcript_sender.clone());
        } else if let Some(collection) = self.collection() {
            let directory = self.directories.get_mut(&collection).unwrap();
            if directory.expired {
                directory.first();
            }
            directory.load(client, self.directory_sender.clone(), cached);
        } else if self.section == 5 {
            self.refresh_config();
        } else if self.section == 6 {
            if let Some(job) = self.operator_job.take() {
                job.abort();
            }
            self.operator_generation += 1;
            let (sender, epoch, generation) =
                (self.io_sender.clone(), self.epoch, self.operator_generation);
            self.loading = true;
            self.operator_job = Some(tokio::spawn(async move {
                let result = IoKind::Commander(generation, Box::new(client.get("commander").await));
                let _ = sender.send(IoReply { epoch, result }).await;
            }));
        }
        self.dirty = true;
    }

    fn open_connection(&mut self) {
        self.form_kind = FormKind::Connection;
        self.form = Some(Form::new(
            "Hangar connection",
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
        self.pointer.clear();
        self.dirty = true;
    }

    fn submit_form(&mut self) -> Result<()> {
        let Some(form) = self.form.take() else {
            return Ok(());
        };
        match self.form_kind {
            FormKind::Connection => {
                let values = form.values();
                let parsed = (|| -> Result<ConnectionSettings> {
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
                        Service::Hangar,
                        settings.ca_file.as_deref(),
                    )?;
                    Ok(settings)
                })();
                match parsed {
                    Ok(settings) => {
                        self.settings = settings;
                        self.profile_name = values[2].trim().into();
                        self.connect(false);
                    }
                    Err(error) => {
                        self.form = Some(form);
                        return Err(error);
                    }
                }
            }
            FormKind::Filters => {
                let collection = self.collection().unwrap();
                let values = form.values();
                let filters = collection
                    .filter_fields()
                    .iter()
                    .zip(values)
                    .filter(|(_, value)| !value.trim().is_empty())
                    .map(|((key, _), value)| ((*key).into(), value.trim().into()))
                    .collect();
                self.directories
                    .get_mut(&collection)
                    .unwrap()
                    .filter(filters);
                self.detail = None;
                self.reading = false;
                self.refresh(false);
            }
            FormKind::NodeTarget => {
                let target = match membership::Target::from_fields(&form.values()) {
                    Ok(target) => target,
                    Err(error) => {
                        self.form = Some(form);
                        return Err(error);
                    }
                };
                let Some(client) = self.client.clone() else {
                    self.form = Some(form);
                    bail!("Connect to Hangar first");
                };
                self.dialog_serial += 1;
                let mut dialog =
                    membership::Membership::new(self.dialog_serial, Some(target), None);
                dialog.refresh(client.clone(), self.membership_sender.clone());
                let request = dialog.probe_request(client, false)?;
                self.command.clear_error();
                self.command.start(request, self.command_sender.clone());
                self.membership = Some(dialog);
                self.keyboard_focus = None;
                self.error = None;
            }
            FormKind::CatalogValue(index) => {
                if let Some(dialog) = &mut self.catalog {
                    dialog.set(index, form.values()[0].clone());
                    dialog.screen = catalog::Screen::Fields;
                }
            }
            FormKind::DiscardCatalog => {
                self.catalog = None;
                self.error = None;
                self.command.clear_error();
            }
            FormKind::ConfigValue => {
                let key = self
                    .configuration
                    .edit_key
                    .clone()
                    .ok_or_else(|| anyhow::anyhow!("No setting is selected"))?;
                if let Err(error) = self.configuration.set_key(&key, &form.values()[0]) {
                    self.form = Some(form);
                    return Err(error);
                }
                self.configuration.screen = config::Screen::Settings;
                self.configuration.edit_key = None;
                self.keyboard_focus = None;
                self.error = None;
            }
            FormKind::ConfigDeparture => {
                self.configuration.discard()?;
                self.suspended_form = None;
                if let Some(action) = self.config_departure.take() {
                    self.action(action);
                }
            }
            FormKind::Quit => {
                self.quit = true;
            }
        }
        Ok(())
    }

    fn focus_control(&mut self, backwards: bool) {
        let actions = self
            .hits
            .iter()
            .map(|hit| hit.action.clone())
            .collect::<Vec<_>>();
        if actions.is_empty() {
            return;
        }
        let current = self
            .keyboard_focus
            .as_ref()
            .and_then(|focus| actions.iter().position(|action| action == focus));
        let next = if backwards {
            current.map_or(actions.len() - 1, |index| {
                (index + actions.len() - 1) % actions.len()
            })
        } else {
            current.map_or(0, |index| (index + 1) % actions.len())
        };
        self.keyboard_focus = Some(actions[next].clone());
        self.dirty = true;
    }

    fn scroll_membership(&mut self, delta: isize) {
        if let Some(dialog) = &mut self.membership {
            dialog
                .reader
                .scroll(delta, self.detail_area.height.saturating_sub(2).into());
            self.dirty = true;
        }
    }

    fn membership_action(&mut self, action: membership::Action) -> Result<()> {
        let Some(client) = self.client.clone() else {
            bail!("Connect to Hangar first");
        };
        let Some(dialog) = &mut self.membership else {
            return Ok(());
        };
        match action {
            membership::Action::Retry => {
                self.error = None;
                self.command.retry(self.command_sender.clone());
            }
            membership::Action::Approve | membership::Action::Commit => {
                let request = if action == membership::Action::Approve {
                    dialog.probe_request(client, true)?
                } else {
                    dialog.commit_request(client)?
                };
                self.command.clear_error();
                self.error = None;
                self.command.start(request, self.command_sender.clone());
            }
            membership::Action::Refresh => {
                dialog.refresh(client, self.membership_sender.clone());
                self.error = None;
            }
            membership::Action::Next | membership::Action::First => {
                if dialog.page(action == membership::Action::First) {
                    dialog.refresh(client, self.membership_sender.clone());
                }
            }
            membership::Action::Edit => {
                if let Some(target) = &dialog.target {
                    self.form_kind = FormKind::NodeTarget;
                    self.form = Some(Form::new(
                        "Edit SSH target",
                        target.fields(),
                        "Verify installation",
                    ));
                }
            }
        }
        Ok(())
    }

    fn command_reply(&mut self, reply: command::Reply) {
        if self
            .command
            .pending
            .as_ref()
            .is_none_or(|pending| pending.key != reply.key)
        {
            return;
        }
        let config_write = self.configuration.saving;
        let original = if config_write {
            self.command.pending.clone()
        } else {
            None
        };
        let result = self.command.accept(reply);
        if let Some(original) = original {
            self.config_command_reply(result.as_ref(), original);
        }
        if let Some(result) = result.as_ref()
            && self.catalog.is_some()
        {
            self.catalog_saved(result);
        }
        if let Some(result) = result
            && let Some(dialog) = &mut self.membership
        {
            match dialog.phase {
                membership::Phase::Probe => match serde_json::from_value(result) {
                    Ok(probe) => {
                        dialog.probe = Some(probe);
                        self.error = None;
                    }
                    Err(error) => {
                        self.error = Some(format!("Invalid SSH verification response: {error}"))
                    }
                },
                membership::Phase::Add | membership::Phase::Remove => {
                    self.status =
                        "Membership updated · historical instances and Conversations retained"
                            .into();
                    self.membership = None;
                    self.detail = None;
                    self.detail_focus = false;
                    self.directories
                        .get_mut(&Collection::Nodes)
                        .unwrap()
                        .first();
                    self.refresh(false);
                }
            }
        }
        self.pointer.clear();
        self.keyboard_focus = None;
        self.dirty = true;
    }

    fn open_current(&mut self) {
        let Some(record) = self
            .directory()
            .and_then(|directory| directory.current())
            .cloned()
        else {
            return;
        };
        if let Record::Conversation(conversation) = &record {
            if conversation.matching_anchors.len() > 1 {
                self.search_hits = Some((conversation.clone(), 0));
                self.keyboard_focus = None;
                return;
            }
            self.action(Action::Conversation(
                conversation.id.clone(),
                conversation
                    .matching_anchors
                    .first()
                    .map(|anchor| anchor.sequence),
                Some(conversation.latest_sequence),
            ));
        } else {
            self.detail = Some(record);
            self.detail_focus = true;
            self.detail_reader.start();
        }
    }

    pub fn action(&mut self, action: Action) {
        let result: Result<()> = (|| {
            if self.catalog.is_some() {
                if !matches!(
                    action,
                    Action::Catalog(_) | Action::Back | Action::Quit | Action::Edit(_)
                ) {
                    bail!("Close the catalog draft before changing views or connection");
                }
                if self.command.locked()
                    && !matches!(action, Action::Catalog(catalog::Action::Retry))
                {
                    bail!(
                        "Resolve the original catalog command before leaving or editing its target"
                    );
                }
            }
            if self.membership.is_some() {
                if !matches!(
                    action,
                    Action::Membership(_) | Action::Back | Action::Quit | Action::Edit(_)
                ) {
                    bail!("Close the membership dialog before changing views or connection");
                }
                if self.command.locked()
                    && !matches!(action, Action::Membership(membership::Action::Retry))
                {
                    bail!(
                        "Resolve the original membership command before leaving or editing its target"
                    );
                }
            }
            if self.guard_config_departure(&action)? {
                return Ok(());
            }
            match action {
                Action::Actions => {
                    self.palette = Some(0);
                    self.keyboard_focus = None;
                }
                Action::Menu => {
                    self.navigation = !self.navigation;
                    self.nav_selected = self.section;
                    self.keyboard_focus = None;
                }
                Action::Navigate(index) => {
                    if let Some(collection) = self.collection() {
                        self.directories.get_mut(&collection).unwrap().cancel();
                    }
                    if let Some(job) = self.operator_job.take() {
                        job.abort();
                    }
                    self.operator_generation += 1;
                    self.search_hits = None;
                    if index != 5 {
                        self.configuration.cancel_read();
                        self.configuration.screen = config::Screen::Settings;
                    }
                    self.section = index.min(7);
                    self.navigation = false;
                    self.keyboard_focus = None;
                    self.detail = None;
                    self.reading = false;
                    self.detail_focus = self.section >= 5;
                    self.palette = None;
                    self.refresh(true);
                }
                Action::Select(id) => {
                    if let Some(collection) = self.collection() {
                        let directory = self.directories.get_mut(&collection).unwrap();
                        if let Some(index) = directory
                            .page
                            .as_ref()
                            .and_then(|page| page.items.iter().position(|record| record.id() == id))
                        {
                            directory.selected = index;
                            self.open_current();
                        }
                    }
                }
                Action::Open => {
                    if !self.reading {
                        self.open_current();
                    }
                }
                Action::Back => {
                    if self.form.is_some() {
                        if matches!(self.form_kind, FormKind::ConfigDeparture) {
                            self.config_departure = None;
                        }
                        self.form = None;
                        if let Some((kind, form)) = self.suspended_form.take() {
                            self.form_kind = kind;
                            self.form = Some(form);
                        }
                    } else if self.catalog.is_some() {
                        self.catalog_action(catalog::Action::Back)?;
                    } else if self.membership.is_some() {
                        self.membership = None;
                        self.command.clear_error();
                        self.error = None;
                    } else if self.search_hits.is_some() {
                        self.search_hits = None;
                    } else if self.palette.is_some() {
                        self.palette = None;
                    } else if self.help {
                        self.help = false;
                    } else if self.navigation {
                        self.navigation = false;
                    } else {
                        self.reading = false;
                        self.detail = None;
                        self.detail_focus = false;
                    }
                }
                Action::Next | Action::Previous | Action::First => {
                    let Some(client) = self.client.clone() else {
                        return Ok(());
                    };
                    if self.reading {
                        if action == Action::First {
                            self.transcript.load(
                                transcript::WindowAnchor::Around(1),
                                transcript::Selection::First,
                                client,
                                self.transcript_sender.clone(),
                            );
                        } else {
                            self.transcript.page(
                                action == Action::Next,
                                client,
                                self.transcript_sender.clone(),
                            );
                        }
                    } else if let Some(collection) = self.collection() {
                        let directory = self.directories.get_mut(&collection).unwrap();
                        let moved = match action {
                            Action::Next => directory.next_page(),
                            Action::Previous => directory.previous_page(),
                            _ => {
                                directory.first();
                                true
                            }
                        };
                        if moved {
                            self.detail = None;
                            directory.load(client, self.directory_sender.clone(), true);
                        }
                    }
                }
                Action::Refresh => {
                    if self.client.is_some() {
                        self.refresh(false);
                    } else {
                        self.connect(true);
                    }
                }
                Action::Help => self.help = !self.help,
                Action::Quit => {
                    if self.catalog.is_some() && self.form.is_none() {
                        self.form_kind = FormKind::Quit;
                        self.form = Some(Form::new(
                            "Discard catalog draft and quit?",
                            [],
                            "Discard and quit",
                        ));
                    } else if self.membership.is_some() && self.form.is_none() {
                        self.form_kind = FormKind::Quit;
                        self.form = Some(Form::new(
                            "Discard membership draft and quit?",
                            [],
                            "Discard and quit",
                        ));
                    } else if let Some(form) = self.form.take() {
                        if matches!(self.form_kind, FormKind::Quit) {
                            self.form = Some(form);
                            return Ok(());
                        }
                        self.suspended_form = Some((self.form_kind, form));
                        self.form_kind = FormKind::Quit;
                        self.form =
                            Some(Form::new("Discard draft and quit?", [], "Discard and quit"));
                    } else {
                        self.quit = true;
                    }
                }
                Action::Filter => {
                    if let Some(directory) = self.directory() {
                        if directory.collection.filter_fields().is_empty() {
                            return Ok(());
                        }
                        self.form = Some(Form::new(
                            "Filter stored records",
                            directory
                                .collection
                                .filter_fields()
                                .iter()
                                .map(|(key, label)| {
                                    (
                                        (*label).into(),
                                        directory.filters.get(*key).cloned().unwrap_or_default(),
                                    )
                                }),
                            "Apply filters",
                        ));
                        self.form_kind = FormKind::Filters;
                    }
                }
                Action::Connection => self.open_connection(),
                Action::SaveConnection => {
                    profile::save(
                        &self.profile_path,
                        &self.profile_name,
                        Service::Hangar,
                        &self.settings,
                    )?;
                    self.status = format!("Saved local profile {}", self.profile_name);
                }
                Action::FocusList => {
                    if self.list_area.width == 0 && self.section < 5 {
                        self.reading = false;
                        self.detail = None;
                    }
                    self.detail_focus = self.section >= 5;
                    self.keyboard_focus = None;
                }
                Action::FocusDetail => {
                    if self.detail.is_none() && !self.reading && self.collection().is_some() {
                        self.open_current();
                    }
                    self.detail_focus = true;
                    self.keyboard_focus = None;
                }
                Action::Instances(node) => {
                    self.section = 1;
                    self.reading = false;
                    self.detail = None;
                    self.detail_focus = false;
                    self.directories
                        .get_mut(&Collection::Instances)
                        .unwrap()
                        .filter(BTreeMap::from([("node_id".into(), node)]));
                    self.refresh(false);
                }
                Action::Conversation(id, anchor, highest) => {
                    self.search_hits = None;
                    if let Some(client) = self.client.clone() {
                        self.transcript.open(
                            id,
                            anchor,
                            highest,
                            client,
                            self.transcript_sender.clone(),
                        );
                        self.reading = true;
                        self.detail_focus = true;
                        self.keyboard_focus = None;
                    }
                }
                Action::Latest => {
                    if let Some(client) = self.client.clone() {
                        self.transcript
                            .latest(client, self.transcript_sender.clone());
                    }
                }
                Action::PreviousEntry | Action::NextEntry => {
                    if self.reading {
                        let selected = self.transcript.selected;
                        if action == Action::PreviousEntry && selected > 0 {
                            self.transcript.select(selected - 1);
                        } else if action == Action::NextEntry
                            && self
                                .transcript
                                .window
                                .as_ref()
                                .is_some_and(|window| selected + 1 < window.items.len())
                        {
                            self.transcript.select(selected + 1);
                        }
                    }
                }
                Action::AddNode => {
                    if self.client.is_none() {
                        bail!("Connect to Hangar first");
                    }
                    self.form_kind = FormKind::NodeTarget;
                    self.form = Some(Form::new(
                        "Add a Secondary node",
                        membership::Target::default().fields(),
                        "Verify installation",
                    ));
                    self.keyboard_focus = None;
                }
                Action::RemoveNode => {
                    let Some(Record::Node(node)) = &self.detail else {
                        bail!("Open the exact Secondary first");
                    };
                    if node.role == "main" || node.retired_at.is_some() {
                        bail!("Main and retired nodes cannot be removed");
                    }
                    let Some(client) = self.client.clone() else {
                        bail!("Connect to Hangar first");
                    };
                    self.dialog_serial += 1;
                    let mut dialog =
                        membership::Membership::new(self.dialog_serial, None, Some(node.clone()));
                    dialog.refresh(client, self.membership_sender.clone());
                    self.command.clear_error();
                    self.membership = Some(dialog);
                    self.keyboard_focus = None;
                    self.error = None;
                }
                Action::Membership(action) => self.membership_action(action)?,
                Action::CatalogOpen(mode) => self.open_catalog(mode)?,
                Action::Catalog(action) => self.catalog_action(action)?,
                Action::Configuration(action) => self.config_action(action)?,
                Action::MetricDrill(code) => {
                    let view = self.commander.as_ref().ok_or_else(|| {
                        anyhow::anyhow!("Load Commander before opening a measurement")
                    })?;
                    let (collection, filters) = crate::commander::drilldown(view, &code)?;
                    self.directories
                        .get_mut(&collection)
                        .unwrap()
                        .filter(filters);
                    let index = Collection::ALL
                        .iter()
                        .position(|item| *item == collection)
                        .unwrap();
                    self.action(Action::Navigate(index));
                }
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
        if self.detail_focus && self.reading {
            self.transcript
                .reader
                .scroll(delta, self.detail_area.height.saturating_sub(4).into());
        } else if self.detail_focus && (self.detail.is_some() || self.section >= 5) {
            self.detail_reader
                .scroll(delta, self.detail_area.height.saturating_sub(3).into());
        } else if let Some(collection) = self.collection() {
            self.directories
                .get_mut(&collection)
                .unwrap()
                .move_selection(delta);
        }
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
        if self.catalog.is_some() {
            self.catalog_key(key);
            return;
        }
        if self.section == 5
            && matches!(self.configuration.screen, config::Screen::Object { .. })
            && !self.navigation
            && !self.help
            && self.palette.is_none()
        {
            self.config_key(key);
            return;
        }
        if key.code == KeyCode::Char('q') {
            self.action(Action::Quit);
            return;
        }
        if self.help {
            if matches!(key.code, KeyCode::Esc | KeyCode::Char('?')) {
                self.action(Action::Back);
            }
            return;
        }
        if self.membership.is_some() {
            match key.code {
                KeyCode::Tab | KeyCode::BackTab => self.focus_control(key.code == KeyCode::BackTab),
                KeyCode::Enter => {
                    if let Some(action) = self.keyboard_focus.clone() {
                        self.action(action);
                    }
                }
                KeyCode::Esc => self.action(Action::Back),
                KeyCode::Up | KeyCode::Char('k') => self.scroll_membership(-1),
                KeyCode::Down | KeyCode::Char('j') => self.scroll_membership(1),
                KeyCode::Home => {
                    self.membership.as_mut().unwrap().reader.start();
                    self.dirty = true;
                }
                KeyCode::End => {
                    self.membership
                        .as_mut()
                        .unwrap()
                        .reader
                        .end(self.detail_area.height.saturating_sub(2).into());
                    self.dirty = true;
                }
                KeyCode::Char('r') => self.action(Action::Membership(if self.command.locked() {
                    membership::Action::Retry
                } else {
                    membership::Action::Refresh
                })),
                _ => {}
            }
            return;
        }
        if let Some((conversation, selected)) = &mut self.search_hits {
            match key.code {
                KeyCode::Up | KeyCode::Char('k') | KeyCode::BackTab => {
                    *selected = selected.saturating_sub(1);
                }
                KeyCode::Down | KeyCode::Char('j') | KeyCode::Tab => {
                    *selected = (*selected + 1).min(conversation.matching_anchors.len() - 1);
                }
                KeyCode::Enter => {
                    let action = Action::Conversation(
                        conversation.id.clone(),
                        Some(conversation.matching_anchors[*selected].sequence),
                        Some(conversation.latest_sequence),
                    );
                    self.action(action);
                }
                KeyCode::Esc => self.action(Action::Back),
                _ => {}
            }
            self.dirty = true;
            return;
        }
        if let Some(index) = self.palette {
            match key.code {
                KeyCode::Up | KeyCode::Char('k') => self.palette = Some(index.saturating_sub(1)),
                KeyCode::Down | KeyCode::Char('j') => {
                    self.palette = Some((index + 1).min(view::COMMANDS.len() - 1))
                }
                KeyCode::Enter => self.action(view::COMMANDS[index].1.clone()),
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
                    self.nav_selected = (self.nav_selected + 1) % view::NAVIGATION.len()
                }
                KeyCode::Enter => self.action(Action::Navigate(self.nav_selected)),
                KeyCode::Esc | KeyCode::Char('m') => self.action(Action::Back),
                _ => {}
            }
            self.dirty = true;
            return;
        }
        if self.section == 5 && self.config_key(key) {
            return;
        }
        match key.code {
            KeyCode::Tab | KeyCode::BackTab => {
                self.focus_control(key.code == KeyCode::BackTab);
            }
            KeyCode::Enter => self.action(self.keyboard_focus.clone().unwrap_or(Action::Open)),
            KeyCode::Down | KeyCode::Char('j') => self.move_selection(1),
            KeyCode::Up | KeyCode::Char('k') => self.move_selection(-1),
            KeyCode::Left => self.action(Action::FocusList),
            KeyCode::Right => self.action(Action::FocusDetail),
            KeyCode::PageDown => self.action(Action::Next),
            KeyCode::PageUp => self.action(Action::Previous),
            KeyCode::Home | KeyCode::End => {
                if self.detail_focus && self.reading {
                    if key.code == KeyCode::Home {
                        self.transcript.reader.start();
                    } else {
                        self.transcript
                            .reader
                            .end(self.detail_area.height.saturating_sub(4).into());
                    }
                } else if self.detail_focus && (self.detail.is_some() || self.section >= 5) {
                    if key.code == KeyCode::Home {
                        self.detail_reader.start();
                    } else {
                        self.detail_reader
                            .end(self.detail_area.height.saturating_sub(3).into());
                    }
                } else if let Some(collection) = self.collection() {
                    let directory = self.directories.get_mut(&collection).unwrap();
                    directory.selected = if key.code == KeyCode::Home {
                        0
                    } else {
                        directory
                            .page
                            .as_ref()
                            .map_or(0, |page| page.items.len().saturating_sub(1))
                    };
                }
                self.dirty = true;
            }
            KeyCode::Char('a') if matches!(self.section, 2 | 3) => {
                self.action(Action::CatalogOpen(catalog::Mode::Add))
            }
            KeyCode::Char('c') if matches!(self.section, 2 | 3) => {
                self.action(Action::CatalogOpen(catalog::Mode::Clone))
            }
            KeyCode::Char('e') if matches!(self.section, 2 | 3) => {
                self.action(Action::CatalogOpen(catalog::Mode::Edit))
            }
            KeyCode::Char('d') if matches!(self.section, 2 | 3) => {
                self.action(Action::CatalogOpen(catalog::Mode::Remove))
            }
            KeyCode::Char('a') if self.section == 0 && !self.reading => {
                self.action(Action::AddNode)
            }
            KeyCode::Char('d') if self.section == 0 && !self.reading => {
                self.action(Action::RemoveNode)
            }
            KeyCode::Char('r') => self.action(Action::Refresh),
            KeyCode::Char('m') => self.action(Action::Menu),
            KeyCode::Char('/') => self.action(Action::Filter),
            KeyCode::Char('e') if self.section == 7 => self.action(Action::Connection),
            KeyCode::Char('s') if self.section == 7 => self.action(Action::SaveConnection),
            KeyCode::Char('?') => self.action(Action::Help),
            KeyCode::Char('q') => self.action(Action::Quit),
            KeyCode::Char('l') if self.reading => self.action(Action::Latest),
            KeyCode::Char('i') => {
                if let Some(Record::Node(node)) = &self.detail {
                    self.action(Action::Instances(node.id.clone()));
                }
            }
            KeyCode::Char('c') => {
                if let Some(Record::Instance(agent)) = &self.detail
                    && let Some(id) = &agent.conversation_id
                {
                    self.action(Action::Conversation(id.clone(), None, None));
                }
            }
            KeyCode::Char('[') if self.reading => self.action(Action::PreviousEntry),
            KeyCode::Char(']') if self.reading => self.action(Action::NextEntry),
            KeyCode::Char('p') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                self.action(Action::Actions);
            }
            KeyCode::Esc => self.action(Action::Back),
            _ => {}
        }
    }
}

impl Drop for App {
    fn drop(&mut self) {
        if let Some(job) = self.io_job.take() {
            job.abort();
        }
        if let Some(job) = self.operator_job.take() {
            job.abort();
        }
    }
}

fn retryable(error: &anyhow::Error) -> bool {
    error.downcast_ref::<reqwest::Error>().is_some()
        || error
            .downcast_ref::<ApiFailure>()
            .is_some_and(|error| error.retryable)
}

pub async fn run(arguments: Arguments) -> Result<()> {
    let (io_sender, mut io_receiver) = mpsc::channel(16);
    let (directory_sender, mut directory_receiver) = mpsc::channel(16);
    let (transcript_sender, mut transcript_receiver) = mpsc::channel(16);
    let (membership_sender, mut membership_receiver) = mpsc::channel(16);
    let (command_sender, mut command_receiver) = mpsc::channel(16);
    let (catalog_sender, mut catalog_receiver) = mpsc::channel(16);
    let (config_sender, mut config_receiver) = mpsc::channel(16);
    let mut app = App::new(
        arguments,
        Senders {
            io_sender,
            directory_sender,
            transcript_sender,
            membership_sender,
            command_sender,
            catalog_sender,
            config_sender,
        },
    )?;
    let mut terminal = TerminalSession::enter(app.settings.mouse)?;
    let mut events = EventStream::new();
    let mut next_paint = Instant::now();
    let mut mouse = app.settings.mouse;
    let mut observation = tokio::time::interval(Duration::from_secs(10));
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
                .draw(|frame| view::draw(frame, &mut app, palette))?;
            app.dirty = false;
            next_paint = Instant::now() + Duration::from_millis(33);
        }
        let retry = app
            .retry_at
            .unwrap_or_else(|| Instant::now() + Duration::from_secs(3600));
        tokio::select! {
            event = events.next() => match event {
                Some(Ok(Event::Key(key))) if key.code == KeyCode::Char('z') && key.modifiers.contains(KeyModifiers::CONTROL) => { terminal.suspend_process()?; app.dirty = true; },
                Some(Ok(Event::Key(key))) => app.key(key),
                Some(Ok(Event::Resize(_, _))) => { terminal.screen.clear()?; app.pointer.clear(); app.dirty = true; },
                Some(Ok(Event::Paste(text))) => {
                    if let Some(form) = &mut app.form { form.paste(&text); app.dirty = true; }
                    else if let Some(dialog) = &mut app.catalog && let catalog::Screen::Text { buffer, focus: 0, .. } = &mut dialog.screen { buffer.insert(&text); app.dirty = true; }
                    else if let config::Screen::Object { buffer, focus: 0, .. } = &mut app.configuration.screen { buffer.insert(&text); app.dirty = true; }
                },
                Some(Ok(Event::Mouse(event))) if app.settings.mouse => {
                    let position = Position::new(event.column, event.row);
                    match event.kind {
                        MouseEventKind::Down(MouseButton::Left) => app.pointer.press(position, &app.hits),
                        MouseEventKind::Up(MouseButton::Left) => if let Some(action) = app.pointer.release(position, &app.hits) {
                            if let Action::Edit(FormAction::Focus(index)) = action
                                && let Some(target) = app.hits.iter().find(|target| target.action == Action::Edit(FormAction::Focus(index)))
                                && let Some(form) = &mut app.form { form.click(index, usize::from(position.x - target.area.x), target.area.width.into()); }
                            if action == Action::Catalog(catalog::Action::TextFocus) {
                                app.catalog_click(position);
                            }
                            if action == Action::Configuration(config::Action::ObjectFocus) { app.config_click(position); }
                            app.action(action);
                        },
                        MouseEventKind::ScrollDown | MouseEventKind::ScrollUp if app.form.is_none() && app.palette.is_none() && !app.help && app.search_hits.is_none() => {
                            if app.section == 5 && app.detail_area.contains(position) {
                                app.config_move(if event.kind == MouseEventKind::ScrollDown { 3 } else { -3 });
                                continue;
                            }
                            if app.catalog.is_some() {
                                app.catalog_move(if event.kind == MouseEventKind::ScrollDown { 3 } else { -3 });
                                continue;
                            }
                            if app.membership.is_some() {
                                app.scroll_membership(if event.kind == MouseEventKind::ScrollDown { 3 } else { -3 });
                                continue;
                            }
                            if app.detail_area.contains(position) { app.detail_focus = true; }
                            else if app.list_area.contains(position) { app.detail_focus = false; }
                            else { continue; }
                            app.move_selection(if event.kind == MouseEventKind::ScrollDown { 3 } else { -3 });
                        },
                        _ => {},
                    }
                }
                Some(Err(error)) => return Err(error.into()), None => break, _ => {},
            },
            Some(reply) = io_receiver.recv() => app.io_reply(reply),
            Some(reply) = command_receiver.recv() => app.command_reply(reply),
            Some(reply) = config_receiver.recv() => {
                if app.configuration.accept(reply) { app.pointer.clear(); app.dirty = true; }
            },
            Some(reply) = catalog_receiver.recv() => {
                if let Some(dialog) = &mut app.catalog && dialog.accept(reply) {
                    app.pointer.clear(); app.dirty = true;
                }
            },
            Some(reply) = membership_receiver.recv() => {
                if let Some(dialog) = &mut app.membership && dialog.accept(reply) {
                    app.pointer.clear(); app.dirty = true;
                }
            },
            Some(reply) = directory_receiver.recv() => {
                let retry = reply.result.as_ref().err().is_some_and(retryable);
                if let Some(directory) = app.directories.get_mut(&reply.collection) && directory.accept(reply) { if retry { app.retry_later(); } app.pointer.clear(); app.dirty = true; }
            },
            Some(reply) = transcript_receiver.recv() => { if app.transcript.accept(reply) { app.pointer.clear(); app.dirty = true; } },
            _ = observation.tick(), if app.reading && app.client.is_some() => { app.transcript.poll(app.client.clone().unwrap(), app.transcript_sender.clone()); },
            _ = tokio::time::sleep_until(retry.into()), if app.retry_at.is_some() => app.connect(true),
            _ = tokio::time::sleep_until(next_paint.into()), if app.dirty => {},
            _ = tokio::signal::ctrl_c() => app.action(Action::Quit),
            _ = suspend.recv() => { terminal.suspend_process()?; app.dirty = true; },
            _ = terminate.recv() => break,
        }
    }
    drop(terminal);
    Ok(())
}
