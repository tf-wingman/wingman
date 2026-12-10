mod coding;
mod creation;
mod inbox;
mod reply;
mod settings;
mod work;

use crate::theme;
use anyhow::{Context, Result};
use clap::Parser;
use libadwaita::{self as adw, gtk, prelude::*};
use serde::Deserialize;
use std::{
    cell::{Cell, RefCell},
    collections::HashMap,
    future::Future,
    path::PathBuf,
    rc::Rc,
};
use tokio::{runtime::Handle, task::AbortHandle};
use wingman_client::{
    api::{Meta, Page, Reference, ServiceClient, web_link},
    coding::{
        tool_name,
        transcript::{Entry, Transcript},
    },
    profile::{self, ConnectionSettings, Service},
};

const APP_ID: &str = "org.wingman.Coding";

#[derive(Parser)]
#[command(version, about = "Browse the Wingman fleet and its Conversations")]
pub struct Arguments {
    #[arg(long)]
    url: Option<String>,
    #[arg(long, default_value = "default")]
    profile: String,
    #[arg(long)]
    config: Option<PathBuf>,
    #[arg(long)]
    ca_file: Option<PathBuf>,
    /// Open a specific Wingman thread.
    #[arg(long)]
    thread: Option<uuid::Uuid>,
}

struct Connection {
    path: PathBuf,
    profile: String,
    saved: ConnectionSettings,
    endpoint: String,
    ca_file: Option<PathBuf>,
    thread: Option<uuid::Uuid>,
}

impl Connection {
    fn load(args: Arguments) -> Result<Self> {
        let path = match args.config {
            Some(path) => path,
            None => profile::default_path()?,
        };
        let saved = profile::load(&path, &args.profile, Service::Hangar)?;
        let endpoint = profile::resolve_endpoint(
            args.url.as_deref(),
            std::env::var(Service::Hangar.environment_key())
                .ok()
                .as_deref(),
            saved.url.as_deref(),
        )
        .unwrap_or_default();
        let ca_file = args.ca_file.or_else(|| saved.ca_file.clone());
        Ok(Self {
            path,
            profile: args.profile,
            saved,
            endpoint,
            ca_file,
            thread: args.thread,
        })
    }
}

#[derive(Clone, Deserialize)]
struct Instance {
    id: String,
    label: String,
    node: Reference,
    group: Reference,
    template: Option<Reference>,
    workspace: String,
    connector: String,
    #[serde(default)]
    base_group: String,
    model: String,
    #[serde(default)]
    effort: String,
    status: String,
    #[serde(default)]
    waiting_for_decision: bool,
    reachability: String,
    project_id: Option<String>,
    conversation_id: Option<String>,
}

#[derive(Default)]
struct Request {
    pending: RefCell<Option<AbortHandle>>,
    generation: Cell<u64>,
}

impl Request {
    fn cancel(&self) -> u64 {
        if let Some(request) = self.pending.take() {
            request.abort();
        }
        let generation = self.generation.get() + 1;
        self.generation.set(generation);
        generation
    }
}

#[derive(Default)]
struct Fleet {
    items: Vec<Instance>,
    next: Option<String>,
}

#[derive(Clone, Copy)]
struct ReadingPosition {
    page_start: Option<u64>,
    offset: f64,
}

struct Desktop {
    runtime: Handle,
    connection: Connection,
    client: RefCell<Option<ServiceClient>>,
    connect_request: Request,
    fleet_request: Request,
    transcript_request: Request,
    work_rows: RefCell<HashMap<String, Rc<work::WorkRow>>>,
    transcript_rows: RefCell<HashMap<Vec<u64>, gtk::Widget>>,
    fleet: RefCell<Fleet>,
    selected: RefCell<Option<Instance>>,
    meta: RefCell<Option<Meta>>,
    transcript: RefCell<Option<Transcript>>,
    reading_positions: RefCell<HashMap<(String, String), ReadingPosition>>,
    pending_offset: Cell<Option<f64>>,
    window: adw::ApplicationWindow,
    split: adw::OverlaySplitView,
    inbox: inbox::Inbox,
    empty: gtk::Button,
    restore_request: Request,
    startup: Cell<bool>,
    connect_button: gtk::Button,
    endpoint: gtk::Entry,
    ca_file: gtk::Entry,
    remember: gtk::CheckButton,
    connection_label: gtk::Label,
    new_instance: gtk::Button,
    coding: coding::Composer,
    fleet_status: gtk::Label,
    next_page: gtk::Button,
    refresh: gtk::Button,
    instance_title: gtk::Label,
    instance_details: gtk::Label,
    transcript_status: gtk::Label,
    entries: gtk::Box,
    transcript_scroll: gtk::ScrolledWindow,
    previous_entries: gtk::Button,
    next_entries: gtk::Button,
    latest_entries: gtk::Button,
}

pub fn run(args: Arguments) -> Result<u8> {
    let connection = Rc::new(RefCell::new(Some(Connection::load(args)?)));
    let runtime = tokio::runtime::Runtime::new().context("Start the network runtime")?;
    let handle = runtime.handle().clone();
    let app = adw::Application::builder().application_id(APP_ID).build();
    let desktop = RefCell::new(None::<Rc<Desktop>>);
    app.connect_activate(move |app| {
        if let Some(active) = desktop.borrow().as_ref() {
            active.window.present();
            return;
        }
        let Some(settings) = connection.take() else {
            return;
        };
        let active = Desktop::new(app, handle.clone(), settings);
        active.window.present();
        if !active.endpoint.text().is_empty() {
            active.connect();
        }
        *desktop.borrow_mut() = Some(active);
    });
    Ok(app.run_with_args::<&str>(&[]).get())
}

impl Desktop {
    fn new(app: &adw::Application, runtime: Handle, connection: Connection) -> Rc<Self> {
        let window = adw::ApplicationWindow::builder()
            .application(app)
            .title("Wingman Coding")
            .default_width(1140)
            .default_height(760)
            .build();
        window.add_css_class("coding");

        let split = adw::OverlaySplitView::builder()
            .min_sidebar_width(240.0)
            .max_sidebar_width(240.0)
            .sidebar_width_unit(adw::LengthUnit::Px)
            .show_sidebar(true)
            .build();
        let breakpoint = adw::Breakpoint::new(
            adw::BreakpointCondition::parse("max-width: 660px").expect("valid breakpoint"),
        );
        breakpoint.add_setter(&split, "collapsed", Some(&true.to_value()));
        breakpoint.add_setter(&split, "show-sidebar", Some(&false.to_value()));
        window.add_breakpoint(breakpoint);
        window.set_content(Some(&split));

        let endpoint = gtk::Entry::builder().text(&connection.endpoint).build();
        let ca_file = gtk::Entry::new();
        if let Some(path) = &connection.ca_file {
            ca_file.set_text(&path.to_string_lossy());
        }
        let form = column(6);
        let connection_label = text("Set a Hangar API endpoint to connect.");
        form.append(&connection_label);
        form.append(&field_label("Hangar API endpoint", &endpoint));
        form.append(&endpoint);
        form.append(&field_label("Cluster CA file", &ca_file));
        form.append(&ca_file);
        let remember = gtk::CheckButton::with_label("Save to Wingman profile");
        form.append(&remember);
        let connect_button = gtk::Button::with_label("Connect");
        form.append(&connect_button);
        let new_instance = inbox::navigation("document-new-symbolic", "New thread");
        new_instance.set_sensitive(false);
        let fleet_status = text("");
        fleet_status.add_css_class("muted");
        let next_page = inbox::navigation("go-down-symbolic", "Load more threads");
        let refresh = inbox::navigation("view-refresh-symbolic", "Refresh threads");
        let themes = gtk::DropDown::from_strings(&theme::LABELS);
        themes.update_property(&[gtk::accessible::Property::Label("Color theme")]);
        let inbox = inbox::Inbox::new(
            &split,
            &form,
            &new_instance,
            &fleet_status,
            &next_page,
            &refresh,
            &themes,
        );
        let instance_title = text("Wingman Coding");
        instance_title.add_css_class("session-title");
        instance_title.set_ellipsize(gtk::pango::EllipsizeMode::Middle);
        instance_title.set_wrap(false);
        let instance_details = text("");
        instance_details.set_selectable(true);
        instance_details.add_css_class("session-details");
        let options = gtk::Box::new(gtk::Orientation::Vertical, 1);
        let reveal_detail = inbox::navigation("document-properties-symbolic", "Thread details");
        instance_details.set_visible(false);
        let copy_id = inbox::navigation("edit-copy-symbolic", "Copy thread ID");
        options.append(&reveal_detail);
        options.append(&instance_details);
        options.append(&copy_id);
        let details = inbox::popover(&options);
        let describe = instance_details.downgrade();
        reveal_detail.connect_clicked(move |_| {
            if let Some(describe) = describe.upgrade() {
                describe.set_visible(!describe.is_visible());
            }
        });
        let context = gtk::MenuButton::builder()
            .icon_name("view-more-symbolic")
            .popover(&details)
            .build();
        context.add_css_class("flat");
        context.update_property(&[gtk::accessible::Property::Label("Thread actions")]);
        let threads = inbox::icon_button("sidebar-show-symbolic", "Show Inbox");
        let header = gtk::Box::new(gtk::Orientation::Horizontal, 4);
        header.add_css_class("session-header");
        header.append(&threads);
        header.append(&instance_title);
        header.append(&context);
        let spacer = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        spacer.set_hexpand(true);
        header.append(&spacer);
        header.append(&gtk::WindowControls::new(gtk::PackType::End));
        let handle = gtk::WindowHandle::new();
        handle.set_child(Some(&header));
        let layout = split.clone();
        threads.connect_clicked(move |_| layout.set_show_sidebar(!layout.shows_sidebar()));
        let toggle = threads.downgrade();
        split.connect_show_sidebar_notify(move |layout| {
            if let Some(toggle) = toggle.upgrade() {
                toggle.set_visible(!layout.shows_sidebar() || layout.is_collapsed());
            }
        });
        threads.set_visible(false);

        let content = gtk::Box::new(gtk::Orientation::Vertical, 0);
        content.set_margin_top(8);
        content.set_margin_end(8);
        content.set_margin_bottom(8);
        content.set_margin_start(8);
        content.add_css_class("conversation");
        content.append(&handle);
        split.set_content(Some(&content));
        let empty = gtk::Button::with_label("New thread");
        empty.set_visible(false);
        empty.set_halign(gtk::Align::Center);
        empty.set_valign(gtk::Align::Center);
        let transcript_status = text("");
        content.append(&transcript_status);
        let entries = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let previous_entries = gtk::Button::with_label("Earlier entries");
        let next_entries = gtk::Button::with_label("Later entries");
        let latest_entries = gtk::Button::with_label("Jump to latest");
        for button in [&previous_entries, &next_entries, &latest_entries] {
            button.add_css_class("flat");
        }
        let paging = buttons(&[&previous_entries, &next_entries, &latest_entries]);
        paging.set_halign(gtk::Align::Center);
        content.append(&paging);

        let coding = coding::Composer::new();
        let timeline = gtk::Box::new(gtk::Orientation::Vertical, 10);
        timeline.add_css_class("timeline");
        timeline.set_margin_start(24);
        timeline.set_margin_end(24);
        timeline.append(&empty);
        timeline.append(&entries);
        timeline.append(coding.activity());
        let transcript_scroll = scroller(
            &adw::Clamp::builder()
                .maximum_size(748)
                .tightening_threshold(400)
                .child(&timeline)
                .build(),
        );
        transcript_scroll.set_hscrollbar_policy(gtk::PolicyType::Never);
        let adjust = transcript_scroll.vadjustment();
        let previous_max = Cell::new(0.0_f64);
        adjust.connect_changed(move |adjust| {
            let last = previous_max.replace(adjust.upper() - adjust.page_size());
            if adjust.value() >= last - 32.0 {
                adjust.set_value(adjust.upper() - adjust.page_size());
            }
        });
        content.append(&transcript_scroll);
        coding.container.set_margin_start(12);
        coding.container.set_margin_end(12);
        coding.container.set_margin_bottom(11);
        content.append(
            &adw::Clamp::builder()
                .maximum_size(748)
                .tightening_threshold(400)
                .child(&coding.container)
                .build(),
        );

        let desktop = Rc::new(Self {
            runtime,
            connection,
            client: RefCell::default(),
            connect_request: Request::default(),
            fleet_request: Request::default(),
            transcript_request: Request::default(),
            work_rows: RefCell::default(),
            transcript_rows: RefCell::default(),
            fleet: RefCell::default(),
            selected: RefCell::default(),
            meta: RefCell::default(),
            transcript: RefCell::default(),
            reading_positions: RefCell::default(),
            pending_offset: Cell::default(),
            window,
            split,
            inbox,
            empty,
            restore_request: Request::default(),
            startup: Cell::new(false),
            connect_button,
            endpoint,
            ca_file,
            remember,
            connection_label,
            new_instance,
            coding,
            fleet_status,
            next_page,
            refresh,
            instance_title,
            instance_details,
            transcript_status,
            entries,
            transcript_scroll,
            previous_entries,
            next_entries,
            latest_entries,
        });
        desktop.wire();
        desktop.wire_coding();
        desktop.fleet_buttons(false);
        desktop.transcript_buttons(false);
        desktop.setup_theme(&themes);
        desktop.on_click(&copy_id, {
            let details = details.downgrade();
            move |app| {
                if let Some(instance) = app.selected.borrow().as_ref() {
                    app.window.clipboard().set_text(&instance.id);
                }
                if let Some(details) = details.upgrade() {
                    details.popdown();
                }
            }
        });
        let app = Rc::downgrade(&desktop);
        details.connect_closed(move |_| {
            if let Some(app) = app.upgrade() {
                app.instance_details.set_visible(false);
                app.focus_editor();
            }
        });
        desktop
    }

    fn wire(self: &Rc<Self>) {
        let app = Rc::downgrade(self);
        self.endpoint.connect_activate(move |_| {
            if let Some(app) = app.upgrade() {
                app.connect()
            }
        });
        self.wire_inbox();
        self.on_click(&self.connect_button, Self::connect);
        self.on_click(&self.new_instance, Self::create_instance);
        self.on_click(&self.empty, Self::create_instance);
        self.on_click(&self.refresh, Self::refresh_fleet);
        self.on_click(&self.next_page, |app| {
            let cursor = app.fleet.borrow().next.clone();
            if let Some(cursor) = cursor {
                app.load_fleet(Some(cursor));
            }
        });
        self.on_click(&self.previous_entries, |app| app.page_transcript(false));
        self.on_click(&self.next_entries, |app| app.page_transcript(true));
        self.on_click(&self.latest_entries, |app| {
            let adjust = app.transcript_scroll.vadjustment();
            adjust.set_value(adjust.upper() - adjust.page_size());
            if app
                .transcript
                .borrow()
                .as_ref()
                .is_some_and(|page| page.next_cursor.is_some())
            {
                app.load_transcript(None);
            }
        });
        let latest = self.latest_entries.downgrade();
        let later = self.next_entries.downgrade();
        self.transcript_scroll
            .vadjustment()
            .connect_value_changed(move |adjust| {
                if let Some(latest) = latest.upgrade() {
                    latest.set_visible(
                        later.upgrade().is_some_and(|button| button.is_visible())
                            || adjust.value() < adjust.upper() - adjust.page_size() - 32.0,
                    );
                }
            });
    }

    fn on_click(self: &Rc<Self>, button: &gtk::Button, action: impl Fn(&Rc<Self>) + 'static) {
        let app = Rc::downgrade(self);
        button.connect_clicked(move |_| {
            if let Some(app) = app.upgrade() {
                action(&app)
            }
        });
    }

    fn setup_theme(&self, themes: &gtk::DropDown) {
        let path = self.connection.path.with_file_name("coding-desktop-theme");
        let index = theme::load(Some(&path)).unwrap_or_else(|error| {
            set_status(
                &self.connection_label,
                &format!("Theme preference: {error}"),
                true,
            );
            0
        });
        let provider = gtk::CssProvider::new();
        gtk::style_context_add_provider_for_display(
            &gtk::prelude::WidgetExt::display(&self.window),
            &provider,
            gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
        );
        themes.set_selected(index);
        theme::apply(&provider, index);
        let status = self.connection_label.downgrade();
        themes.connect_selected_notify({
            let provider = provider.clone();
            move |themes| {
                theme::apply(&provider, themes.selected());
                if let (Err(error), Some(status)) = (
                    theme::save(Some(&path), themes.selected()),
                    status.upgrade(),
                ) {
                    set_status(&status, &format!("Saving theme preference: {error}"), true);
                }
            }
        });
        let dropdown = themes.downgrade();
        let handler = adw::StyleManager::default().connect_dark_notify(move |_| {
            if dropdown
                .upgrade()
                .is_some_and(|themes| themes.selected() == 0)
            {
                theme::apply(&provider, 0);
            }
        });
        let handler = RefCell::new(Some(handler));
        self.window.connect_close_request(move |_| {
            if let Some(handler) = handler.take() {
                adw::StyleManager::default().disconnect(handler)
            }
            gtk::glib::Propagation::Proceed
        });
    }

    fn connect(self: &Rc<Self>) {
        let endpoint = self.endpoint.text().trim().to_owned();
        let ca = self.ca_file.text();
        let ca_file = (!ca.trim().is_empty()).then(|| PathBuf::from(ca.trim()));
        let save = self.remember.is_active().then(|| {
            let mut settings = self.connection.saved.clone();
            settings.url = Some(endpoint.clone());
            settings.ca_file = ca_file.clone();
            (
                self.connection.path.clone(),
                self.connection.profile.clone(),
                settings,
            )
        });
        self.fleet_request.cancel();
        self.restore_request.cancel();
        self.save_draft();
        self.save_reading_position();
        self.startup.set(true);
        self.new_instance.set_sensitive(false);
        self.client.take();
        self.meta.take();
        self.reset_selection();
        self.clear_fleet();
        self.connect_button.set_sensitive(false);
        set_status(&self.connection_label, "Connecting to Hangar…", false);
        self.start(
            |app| &app.connect_request,
            async move {
                let client = ServiceClient::new(&endpoint, Service::Hangar, ca_file.as_deref())?;
                let meta = client.connect().await?;
                let save_error = save.and_then(|(path, name, settings)| {
                    profile::save(&path, &name, Service::Hangar, &settings).err()
                });
                Ok((client, meta, save_error))
            },
            |app, result| {
                app.connect_button.set_sensitive(true);
                match result {
                    Ok((client, meta, save_error)) => {
                        let label = meta
                            .deployment
                            .label
                            .as_deref()
                            .unwrap_or(client.base.as_str());
                        if let Some(error) = save_error {
                            set_status(
                                &app.connection_label,
                                &format!("{label} · Saving profile: {error:#}"),
                                true,
                            );
                        } else {
                            set_status(&app.connection_label, label, false);
                        }
                        app.inbox.close_settings();
                        app.new_instance.set_sensitive(
                            meta.capabilities
                                .iter()
                                .any(|capability| capability == "coding_turns"),
                        );
                        app.meta.replace(Some(meta));
                        app.client.replace(Some(client));
                        app.refresh_fleet();
                    }
                    Err(error) => {
                        set_status(
                            &app.connection_label,
                            &format!("Connection failed · {error:#}"),
                            true,
                        );
                        app.open_connection_settings();
                    }
                }
            },
        );
    }

    fn clear_fleet(&self) {
        self.fleet.replace(Fleet::default());
        self.inbox.reset();
        clear(&self.inbox.open_rows);
        clear(&self.inbox.draft_rows);
        self.fleet_status.set_text("");
        self.fleet_buttons(false);
    }

    fn reset_selection(self: &Rc<Self>) {
        self.transcript_request.cancel();
        self.selected.take();
        self.pending_offset.set(None);
        self.open_composer();
        self.transcript.take();
        self.instance_title.set_text("Wingman Coding");
        self.empty.set_visible(false);
        self.instance_details.set_text("");
        self.transcript_status.set_text("");
        clear(&self.entries);
        self.work_rows.borrow_mut().clear();
        self.transcript_rows.borrow_mut().clear();
        self.transcript_buttons(false);
    }

    fn refresh_fleet(self: &Rc<Self>) {
        self.load_fleet(None);
    }

    fn load_fleet(self: &Rc<Self>, cursor: Option<String>) {
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        let lifecycle = if self.inbox.ended.get() {
            "ended"
        } else {
            "open"
        };
        let path = page_path("instances", Some(lifecycle), cursor.as_deref());
        self.fleet_buttons(true);
        set_status(&self.fleet_status, "Loading threads…", false);
        self.start(
            |app| &app.fleet_request,
            async move { client.get::<Page<Instance>>(&path).await },
            move |app, result| {
                match result {
                    Ok(page) => {
                        let mut fleet = app.fleet.borrow_mut();
                        if cursor.is_none() {
                            fleet.items.clear();
                        }
                        fleet.items.extend(page.items);
                        fleet.next = page.next_cursor;
                        drop(fleet);
                        app.render_inbox();
                        app.restore_selection();
                    }
                    Err(error) => set_status(
                        &app.fleet_status,
                        &format!("Loading threads failed · {error:#}"),
                        true,
                    ),
                }
                app.fleet_buttons(false);
            },
        );
    }

    fn fleet_buttons(&self, loading: bool) {
        let has_next = self.fleet.borrow().next.is_some();
        self.next_page.set_visible(has_next);
        self.next_page.set_sensitive(!loading && has_next);
        self.refresh.set_sensitive(self.client.borrow().is_some());
    }

    fn select(self: &Rc<Self>, id: &str) {
        let fleet = self.fleet.borrow();
        let Some(instance) = fleet.items.iter().find(|instance| instance.id == id) else {
            return;
        };
        let instance = instance.clone();
        drop(fleet);
        self.open_instance(instance);
    }

    fn open_instance(self: &Rc<Self>, instance: Instance) {
        self.save_draft();
        self.save_reading_position();
        self.transcript_request.cancel();
        self.transcript.take();
        clear(&self.entries);
        self.work_rows.borrow_mut().clear();
        self.transcript_rows.borrow_mut().clear();
        self.describe_instance(&instance);
        self.save_thread(&instance);
        self.selected.replace(Some(instance));
        if self.split.is_collapsed() {
            self.split.set_show_sidebar(false);
        }
        self.empty.set_visible(false);
        self.open_composer();
        self.render_inbox();
        let position = self
            .reading_key()
            .and_then(|key| self.reading_positions.borrow().get(&key).copied());
        self.pending_offset.set(position.map(|value| value.offset));
        self.load_transcript_page(None, position.and_then(|value| value.page_start));
        self.focus_editor();
    }

    fn apply_instance_settings(&self, instance: Instance, deployment: &str) {
        if self
            .meta
            .borrow()
            .as_ref()
            .is_some_and(|meta| meta.deployment.id == deployment)
            && self
                .selected
                .borrow()
                .as_ref()
                .is_some_and(|selected| selected.id == instance.id)
        {
            self.describe_instance(&instance);
            self.selected.replace(Some(instance));
            self.render_composer();
        }
    }

    fn describe_instance(&self, instance: &Instance) {
        let host = instance.node.label.as_deref().unwrap_or(&instance.node.id);
        let workspace = PathBuf::from(&instance.workspace);
        let name = workspace
            .file_name()
            .and_then(|name| name.to_str())
            .unwrap_or("/");
        self.instance_title
            .set_text(&format!("{name}  /  {}", instance.label));
        self.instance_title
            .set_tooltip_text(Some(&instance.workspace));
        let role = instance
            .group
            .label
            .as_deref()
            .unwrap_or(&instance.group.id);
        let project = instance
            .project_id
            .as_ref()
            .map(|id| format!("\nProject {id}"))
            .unwrap_or_default();
        self.instance_details.set_text(&format!(
            "{host} · {role} · {} / {} · {} · {}\n{}{project}",
            tool_name(&instance.connector),
            instance.model,
            instance.status,
            instance.reachability,
            format_args!("{}\n{}", instance.workspace, instance.id)
        ));
    }

    fn reading_key(&self) -> Option<(String, String)> {
        Some((
            self.meta.borrow().as_ref()?.deployment.id.clone(),
            self.selected.borrow().as_ref()?.id.clone(),
        ))
    }

    fn save_reading_position(&self) {
        let transcript = self.transcript.borrow();
        let (Some(key), Some(transcript)) = (self.reading_key(), transcript.as_ref()) else {
            return;
        };
        let adjust = self.transcript_scroll.vadjustment();
        let page_start = transcript
            .next_cursor
            .as_ref()
            .and_then(|_| transcript.items.first().map(|entry| entry.sequence));
        self.reading_positions.borrow_mut().insert(
            key,
            ReadingPosition {
                page_start,
                offset: adjust.value(),
            },
        );
    }

    fn restore_reading_offset(self: &Rc<Self>) {
        let (Some(offset), Some(key)) = (self.pending_offset.take(), self.reading_key()) else {
            return;
        };
        let app = Rc::downgrade(self);
        let layout_pending = Cell::new(true);
        self.transcript_scroll.add_tick_callback(move |scroll, _| {
            // Wait for the populated transcript to receive its allocation.
            if layout_pending.replace(false) {
                return gtk::glib::ControlFlow::Continue;
            }
            if app
                .upgrade()
                .is_some_and(|app| app.reading_key().as_ref() == Some(&key))
            {
                scroll.vadjustment().set_value(offset);
            }
            gtk::glib::ControlFlow::Break
        });
    }

    fn page_transcript(self: &Rc<Self>, forward: bool) {
        let next = self.transcript.borrow().as_ref().and_then(|page| {
            if forward {
                page.next_cursor.clone()
            } else {
                page.previous_cursor.clone()
            }
        });
        if let Some(cursor) = next {
            self.load_transcript(Some(cursor))
        }
    }

    fn conversation_id(&self) -> Option<String> {
        self.selected.borrow().as_ref()?.conversation_id.clone()
    }

    fn load_transcript(self: &Rc<Self>, cursor: Option<String>) {
        self.load_transcript_page(cursor, None);
    }

    fn load_transcript_page(self: &Rc<Self>, cursor: Option<String>, page_start: Option<u64>) {
        let (Some(client), Some(id)) = (self.client.borrow().clone(), self.conversation_id())
        else {
            set_status(
                &self.transcript_status,
                "No Conversation has been recorded for this instance.",
                false,
            );
            self.transcript_buttons(false);
            return;
        };
        let mut path = page_path(
            &format!("conversations/{id}/entries"),
            None,
            cursor.as_deref(),
        );
        if let Some(sequence) = page_start {
            path.push_str(&format!("&after={}", sequence.saturating_sub(1)));
        }
        self.transcript_buttons(true);
        set_status(&self.transcript_status, "Loading Conversation…", false);
        self.start(
            |app| &app.transcript_request,
            async move { client.get::<Transcript>(&path).await },
            |app, result| {
                match result {
                    Ok(page) => {
                        let meta = app.meta.borrow();
                        let mut existing = app.transcript_rows.take();
                        let mut rendered = HashMap::new();
                        let mut saved = std::collections::HashSet::new();
                        let mut tail: Option<gtk::Widget> = None;
                        for row in page.rows() {
                            if let Some(work) = &row[0].work {
                                saved.insert(work.request_id.as_str());
                                if let Some(widget) = app.show_work_evidence(work, &app.entries) {
                                    app.entries.reorder_child_after(&widget, tail.as_ref());
                                    tail = Some(widget.upcast());
                                }
                            }
                            let key: Vec<_> = row.iter().map(|entry| entry.sequence).collect();
                            let widget = existing.remove(&key).unwrap_or_else(|| {
                                let widget: gtk::Widget = if row[0].activity() {
                                    let details = gtk::Box::new(gtk::Orientation::Vertical, 4);
                                    for entry in row {
                                        details.append(&entry_widget(entry, meta.as_ref(), None));
                                    }
                                    let expander = gtk::Expander::builder()
                                        .label(format!("Conversation details · {}", row.len()))
                                        .child(&details)
                                        .build();
                                    expander.add_css_class("muted");
                                    expander.upcast()
                                } else {
                                    let work = row[0].work.as_ref().and_then(|summary| {
                                        app.work_rows.borrow().get(&summary.request_id).cloned()
                                    });
                                    entry_widget(&row[0], meta.as_ref(), work).upcast()
                                };
                                app.entries.append(&widget);
                                widget
                            });
                            app.entries.reorder_child_after(&widget, tail.as_ref());
                            tail = Some(widget.clone());
                            rendered.insert(key, widget);
                        }
                        for widget in existing.into_values() {
                            app.entries.remove(&widget);
                        }
                        app.transcript_rows.replace(rendered);
                        let status = if page.items.is_empty() {
                            "No entries in this Conversation."
                        } else {
                            ""
                        };
                        set_status(&app.transcript_status, status, false);
                        app.work_rows.borrow_mut().retain(|id, row| {
                            if saved.contains(id.as_str()) {
                                return true;
                            }
                            if row.widget.parent().as_ref() == Some(app.entries.upcast_ref()) {
                                app.entries.remove(&row.widget);
                                return false;
                            }
                            row.widget.parent().is_some()
                        });
                        app.transcript.replace(Some(page));
                        app.restore_reading_offset();
                    }
                    Err(error) => set_status(
                        &app.transcript_status,
                        &format!("Loading Conversation failed · {error:#}"),
                        true,
                    ),
                }
                app.transcript_buttons(false);
            },
        );
    }

    fn transcript_buttons(&self, loading: bool) {
        let transcript = self.transcript.borrow();
        let earlier = transcript
            .as_ref()
            .is_some_and(|page| page.previous_cursor.is_some());
        let later = transcript
            .as_ref()
            .is_some_and(|page| page.next_cursor.is_some());
        self.previous_entries.set_visible(earlier);
        self.previous_entries.set_sensitive(!loading && earlier);
        self.next_entries.set_visible(later);
        self.next_entries.set_sensitive(!loading && later);
        let adjust = self.transcript_scroll.vadjustment();
        self.latest_entries
            .set_visible(later || adjust.value() < adjust.upper() - adjust.page_size() - 32.0);
        self.latest_entries
            .set_sensitive(!loading && self.conversation_id().is_some());
    }

    fn start<T: Send + 'static>(
        self: &Rc<Self>,
        request: fn(&Self) -> &Request,
        operation: impl Future<Output = Result<T>> + Send + 'static,
        complete: impl FnOnce(&Rc<Self>, Result<T>) + 'static,
    ) {
        let generation = request(self).cancel();
        let worker = self.runtime.spawn(operation);
        request(self).pending.replace(Some(worker.abort_handle()));
        // A generation is local to this request lane. Cancelled reads never deliver their body.
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let outcome = worker.await;
            let Some(app) = app.upgrade() else { return };
            let request = request(&app);
            if generation == request.generation.get() {
                request.pending.take();
                complete(
                    &app,
                    outcome.map_err(anyhow::Error::from).and_then(|value| value),
                );
            }
        });
    }
}

fn page_path(path: &str, lifecycle: Option<&str>, cursor: Option<&str>) -> String {
    let mut query = url::form_urlencoded::Serializer::new(String::new());
    query.append_pair("limit", "50");
    if let Some(value) = lifecycle {
        query.append_pair("lifecycle", value);
    }
    if let Some(value) = cursor {
        query.append_pair("cursor", value);
    }
    format!("{path}?{}", query.finish())
}

fn column(spacing: i32) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, spacing);
    panel.set_margin_top(12);
    panel.set_margin_bottom(12);
    panel.set_margin_start(12);
    panel.set_margin_end(12);
    panel
}

fn clear(panel: &gtk::Box) {
    while let Some(child) = panel.first_child() {
        panel.remove(&child)
    }
}

fn text(value: &str) -> gtk::Label {
    gtk::Label::builder()
        .label(value)
        .xalign(0.0)
        .wrap(true)
        .wrap_mode(gtk::pango::WrapMode::WordChar)
        .max_width_chars(80)
        .build()
}

fn field_label(title: &str, entry: &gtk::Entry) -> gtk::Label {
    let label = text(title);
    entry.update_property(&[gtk::accessible::Property::Label(title)]);
    label
}

fn buttons(items: &[&gtk::Button]) -> gtk::Box {
    let bar = gtk::Box::new(gtk::Orientation::Horizontal, 6);
    for item in items {
        bar.append(*item)
    }
    bar
}

fn scroller(child: &impl IsA<gtk::Widget>) -> gtk::ScrolledWindow {
    gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .vexpand(true)
        .child(child)
        .build()
}

fn set_status(label: &gtk::Label, value: &str, error: bool) {
    label.set_text(value);
    if error {
        label.add_css_class("coding-error");
    } else {
        label.remove_css_class("coding-error");
    }
    label.set_visible(!value.is_empty());
}

fn entry_widget(entry: &Entry, meta: Option<&Meta>, work: Option<Rc<work::WorkRow>>) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 7);
    panel.add_css_class("conversation-entry");
    if entry.prompt() {
        panel.add_css_class("conversation-prompt");
        panel.set_halign(gtk::Align::End);
        panel.set_margin_start(55);
    } else if !entry.reply() {
        let heading = text(&entry.kind);
        heading.add_css_class("row-title");
        heading.set_tooltip_text(Some(&format!("#{} · {}", entry.sequence, entry.at)));
        panel.append(&heading);
    }
    if entry.prompt() {
        let message = text(entry.content());
        message.set_natural_wrap_mode(gtk::NaturalWrapMode::None);
        message.set_max_width_chars(61);
        message.set_selectable(true);
        let bubble_row = gtk::Box::new(gtk::Orientation::Horizontal, 3);
        bubble_row.append(&message);
        if let Some(prepared) = entry.prepared() {
            let prepared = text(prepared);
            prepared.set_selectable(true);
            prepared.set_max_width_chars(46);
            let scroll = gtk::ScrolledWindow::builder()
                .propagate_natural_height(true)
                .max_content_height(225)
                .hscrollbar_policy(gtk::PolicyType::Never)
                .child(&prepared)
                .build();
            let popup = inbox::popover(&scroll);
            let button = gtk::MenuButton::builder()
                .icon_name("document-properties-symbolic")
                .tooltip_text("Prepared input")
                .popover(&popup)
                .valign(gtk::Align::Start)
                .build();
            button.add_css_class("flat");
            button.add_css_class("prepared-input");
            button.update_property(&[gtk::accessible::Property::Label("Prepared input")]);
            bubble_row.append(&button);
        }
        panel.append(&bubble_row);
    } else {
        reply::append_entry_content(&panel, entry, work);
    }
    for file in &entry.attachments {
        let path = ["files", file.hash.as_str()];
        let query = [("filename", file.filename.as_str())];
        let uri = web_link(meta, "file_store", &path, &query);
        panel.append(&reference_row(&file.filename, &file.hash, uri));
    }
    if let Some(task) = &entry.task_ref {
        let path = ["tasks", task.task_id.as_str()];
        let query: Vec<_> = task
            .entry_id
            .as_deref()
            .map(|id| ("entry", id))
            .into_iter()
            .collect();
        let uri = web_link(meta, "formation", &path, &query);
        panel.append(&reference_row("Task", &task.task_id, uri));
    }
    panel
}

fn reference_row(name: &str, id: &str, uri: Option<url::Url>) -> gtk::Box {
    let row = gtk::Box::new(gtk::Orientation::Vertical, 2);
    if let Some(uri) = uri {
        let link = gtk::LinkButton::with_label(uri.as_str(), name);
        link.set_halign(gtk::Align::Start);
        row.append(&link);
    } else {
        let identifier = text(name);
        identifier.set_selectable(true);
        row.append(&identifier);
    }
    row.set_tooltip_text(Some(id));
    row
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_paging_cursor_and_lifecycle() {
        assert_eq!(
            page_path("instances", Some("ended"), Some("a+b/=")),
            "instances?limit=50&lifecycle=ended&cursor=a%2Bb%2F%3D"
        );
    }
}
