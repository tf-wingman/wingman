mod model;
mod view;

use anyhow::{Result, anyhow};
use crossterm::event::{
    Event, EventStream, KeyCode, KeyEvent, KeyEventKind, KeyModifiers, MouseButton, MouseEventKind,
};
use futures_util::StreamExt;
use model::{Conversation, Instance, page_path};
use ratatui::{layout::Position, widgets::ListState};
use std::{
    collections::VecDeque,
    io::{self, IsTerminal},
    path::PathBuf,
};
use tokio::task::JoinHandle;
use wingman_terminal::{
    Arguments,
    api::{Page, ServiceClient},
    form::{Form, FormAction},
    profile::{self, ConnectionSettings, Service},
    reader::Reader,
    shell::{HitTarget, Pointer},
    terminal::{SUSPEND_SIGNAL, TerminalSession},
    text::inert,
    theme::{ColorDepth, Palette, THEMES},
};

#[derive(Clone, PartialEq, Eq)]
enum Action {
    Menu,
    History,
    Theme,
    Connection,
    Help,
    Navigate(String),
    Form(FormAction),
}

#[derive(Copy, Clone)]
enum Direction {
    First,
    Previous,
    Next,
}

enum Reply {
    Connected(ServiceClient, String),
    Fleet(Page<Instance>, Option<String>, Direction),
    Transcript(Conversation),
}

struct App {
    settings: ConnectionSettings,
    saved: ConnectionSettings,
    prefs: PathBuf,
    profile: String,
    client: Option<ServiceClient>,
    deployment: String,
    form: Option<Form>,
    menu: bool,
    help: bool,
    history: bool,
    fleet: Option<Page<Instance>>,
    fleet_cursor: Option<String>,
    back: VecDeque<Option<String>>,
    selection: ListState,
    reading: bool,
    transcript: Option<Conversation>,
    reader: Reader,
    pending_end: bool,
    job: Option<JoinHandle<Result<Reply>>>,
    error: Option<String>,
    targets: Vec<HitTarget<Action>>,
    detail_rows: usize,
    detail_cols: usize,
}

impl App {
    fn new(args: Arguments) -> Result<Self> {
        let path = args.config.map_or_else(profile::default_path, Ok)?;
        let baseline = profile::load(&path, &args.profile, Service::Hangar)?;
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
            deployment: String::new(),
            form: None,
            menu: false,
            help: false,
            history: false,
            fleet: None,
            fleet_cursor: None,
            back: VecDeque::new(),
            selection: ListState::default(),
            reading: false,
            transcript: None,
            reader: Reader::default(),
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
        self.client = None;
        self.deployment.clear();
        self.fleet = None;
        self.fleet_cursor = None;
        self.back.clear();
        self.selection = ListState::default();
        self.reading = false;
        self.transcript = None;
        self.error = None;
        let Some(url) = self.settings.url.clone() else {
            self.connection_form();
            return;
        };
        let ca = self.settings.ca_file.clone();
        self.job = Some(tokio::spawn(async move {
            let client = ServiceClient::new(&url, Service::Hangar, ca.as_deref())?;
            let meta = client.connect().await?;
            Ok(Reply::Connected(
                client,
                model::label(&meta.deployment).into(),
            ))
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
        let cursor = match direction {
            Direction::First => None,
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
        let path = page_path(&format!("conversations/{id}/entries"), None, cursor);
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Transcript(client.get(&path).await?))
        }));
    }

    fn current(&self) -> Option<&Instance> {
        self.fleet.as_ref()?.items.get(self.selection.selected()?)
    }

    fn reply(&mut self, result: Result<Reply>) {
        match result {
            Ok(Reply::Connected(client, deployment)) => {
                self.client = Some(client);
                self.deployment = deployment;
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
            }
            Ok(Reply::Transcript(window)) => {
                self.reader.set(&window.text(), self.detail_cols);
                self.pending_end = window.next_cursor.is_none();
                self.transcript = Some(window);
            }
            Err(error) => self.error = Some(error.to_string()),
        }
    }

    fn connection_form(&mut self) {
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
        match action {
            FormAction::Focus(index) => form.click(index, column, width),
            FormAction::Cancel => self.form = None,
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
        if self.current().is_none() {
            return;
        }
        self.stop_read();
        self.reading = true;
        self.transcript = None;
        self.reader = Reader::default();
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

    fn action(&mut self, action: Action, column: usize, width: usize) {
        if action != Action::Menu {
            self.menu = false;
        }
        match action {
            Action::Menu => self.menu = !self.menu,
            Action::History => {
                self.history = !self.history;
                self.fleet = None;
                self.selection = ListState::default();
                self.reading = false;
                self.fleet(Direction::First);
            }
            Action::Connection => self.connection_form(),
            Action::Theme => {
                let selected = THEMES
                    .iter()
                    .position(|name| *name == self.settings.theme)
                    .unwrap_or(0);
                self.settings.theme = THEMES[(selected + 1) % THEMES.len()].into();
                self.saved.theme = self.settings.theme.clone();
                self.save_preferences();
            }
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
            Action::Form(action) => self.form_action(action, column, width),
        }
    }

    fn key(&mut self, key: KeyEvent) -> bool {
        if key.modifiers == KeyModifiers::CONTROL && key.code == KeyCode::Char('c') {
            return false;
        }
        if let Some(form) = &mut self.form {
            if let Some(action) = form.key(key) {
                self.form_action(action, 0, 0);
            }
            return true;
        }
        if self.help {
            self.help = false;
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
            KeyCode::Esc if self.menu => self.menu = false,
            KeyCode::Esc | KeyCode::Left | KeyCode::Tab if self.reading => {
                self.stop_read();
                self.reading = false;
                self.error = None;
            }
            KeyCode::Char('r') if self.client.is_none() => self.connect(),
            KeyCode::Char('r') if self.reading => self.load_transcript(Direction::First),
            KeyCode::Char('r') => self.fleet(Direction::First),
            KeyCode::Enter | KeyCode::Right | KeyCode::Tab if !self.reading => self.enter(),
            KeyCode::Up | KeyCode::Char('k') if self.reading => self.reader.scroll(-1, height),
            KeyCode::Down | KeyCode::Char('j') if self.reading => self.reader.scroll(1, height),
            KeyCode::Up | KeyCode::Char('k') => self.select(-1),
            KeyCode::Down | KeyCode::Char('j') => self.select(1),
            KeyCode::PageUp if self.reading => self.reader.scroll(-(height as isize), height),
            KeyCode::PageDown if self.reading => self.reader.scroll(height as isize, height),
            KeyCode::Home if self.reading => self.reader.start(),
            KeyCode::End if self.reading => self.reader.end(height),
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

async fn run(args: Arguments) -> Result<()> {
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
        let palette = Palette::new(&app.settings.theme, depth)?;
        terminal
            .screen
            .draw(|frame| view::draw(frame, &mut app, palette))?;
        tokio::select! {
            result = async { app.job.as_mut().expect("pending read").await }, if app.job.is_some() => {
                app.job = None;
                app.reply(result.map_err(|e| anyhow!(e)).and_then(|r| r));
            }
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
                        if let Some(form) = &mut app.form {
                            form.paste(&text);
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
                                if app.reading {
                                    if !over_fleet {
                                        app.reader.scroll(delta * 3, app.detail_rows);
                                    }
                                } else {
                                    app.select(delta);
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
    Ok(())
}

#[tokio::main]
async fn main() {
    let args = Arguments::parse_for("wingman-coding");
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("wingman-coding requires an interactive terminal");
        std::process::exit(2);
    }
    if let Err(error) = run(args).await {
        eprintln!("{}", inert(&format!("{error:#}")));
        std::process::exit(1);
    }
}
