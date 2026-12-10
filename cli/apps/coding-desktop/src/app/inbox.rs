use super::*;
use std::collections::HashSet;

pub(super) struct Inbox {
    pub open_rows: gtk::Box,
    pub draft_rows: gtk::Box,
    pub ended: Cell<bool>,
    draft_label: gtk::Label,
    list_label: gtk::Label,
    search: gtk::SearchEntry,
    find: gtk::Button,
    threads: gtk::Button,
    history: gtk::Button,
    connection: gtk::Popover,
    menu: gtk::Popover,
    draft_ids: RefCell<HashSet<String>>,
    draft_instances: RefCell<HashMap<String, Instance>>,
}

impl Inbox {
    pub fn new(
        split: &adw::OverlaySplitView,
        form: &gtk::Box,
        new: &gtk::Button,
        status: &gtk::Label,
        next: &gtk::Button,
        refresh: &gtk::Button,
        themes: &gtk::DropDown,
    ) -> Self {
        let sidebar = gtk::Box::new(gtk::Orientation::Vertical, 0);
        sidebar.add_css_class("coding-inbox");
        sidebar.set_width_request(240);
        split.set_sidebar(Some(&sidebar));

        let header = gtk::Box::new(gtk::Orientation::Horizontal, 4);
        header.add_css_class("inbox-header");
        let menu_contents = gtk::Box::new(gtk::Orientation::Vertical, 1);
        let history = navigation("document-open-recent-symbolic", "Ended threads");
        menu_contents.append(&history);
        menu_contents.append(refresh);
        let settings = navigation("preferences-system-symbolic", "Connection");
        menu_contents.append(&settings);
        themes.add_css_class("inbox-theme");
        menu_contents.append(themes);
        let menu = popover(&menu_contents);
        let menu_button = gtk::MenuButton::builder()
            .icon_name("open-menu-symbolic")
            .popover(&menu)
            .tooltip_text("Inbox menu")
            .build();
        menu_button.add_css_class("flat");
        menu_button.update_property(&[gtk::accessible::Property::Label("Inbox menu")]);
        let connection = popover(form);
        connection.add_css_class("connection-menu");
        connection.set_parent(&menu_button);
        connection.set_position(gtk::PositionType::Bottom);
        let settings_popup = connection.downgrade();
        let current_menu = menu.downgrade();
        settings.connect_clicked(move |_| {
            if let Some(menu) = current_menu.upgrade() {
                menu.popdown();
            }
            if let Some(popup) = settings_popup.upgrade() {
                popup.popup();
            }
        });
        let collapse = icon_button("sidebar-hide-symbolic", "Hide Inbox");
        let layout = split.downgrade();
        collapse.connect_clicked(move |_| {
            if let Some(layout) = layout.upgrade() {
                layout.set_show_sidebar(false);
            }
        });
        let spacer = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        spacer.set_hexpand(true);
        header.append(&menu_button);
        header.append(&spacer);
        header.append(&collapse);
        let handle = gtk::WindowHandle::new();
        handle.set_child(Some(&header));
        sidebar.append(&handle);

        let threads = navigation("view-list-symbolic", "Threads");
        let find = navigation("system-search-symbolic", "Find thread");
        let search = gtk::SearchEntry::builder()
            .placeholder_text("Find thread")
            .visible(false)
            .build();
        search.add_css_class("inbox-find");
        search.update_property(&[gtk::accessible::Property::Label("Find thread")]);
        sidebar.append(&threads);
        sidebar.append(&find);
        sidebar.append(new);
        sidebar.append(&search);

        let rows = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let draft_label = section_label("Drafts");
        let draft_rows = gtk::Box::new(gtk::Orientation::Vertical, 2);
        let list_label = section_label("Open threads");
        let open_rows = gtk::Box::new(gtk::Orientation::Vertical, 2);
        rows.append(&draft_label);
        rows.append(&draft_rows);
        rows.append(&list_label);
        rows.append(&open_rows);
        status.add_css_class("inbox-status");
        rows.append(status);
        rows.append(next);
        sidebar.append(&scroller(&rows));
        draft_label.set_visible(false);
        draft_rows.set_visible(false);
        Self {
            open_rows,
            draft_rows,
            ended: Cell::new(false),
            draft_label,
            list_label,
            search,
            find,
            threads,
            history,
            connection,
            menu,
            draft_ids: RefCell::default(),
            draft_instances: RefCell::default(),
        }
    }

    pub(super) fn close_settings(&self) {
        self.connection.popdown();
    }

    pub(super) fn reset(&self) {
        self.draft_ids.borrow_mut().clear();
        self.draft_instances.borrow_mut().clear();
        self.draft_label.set_visible(false);
        self.draft_rows.set_visible(false);
    }
}

impl Desktop {
    pub(super) fn wire_inbox(self: &Rc<Self>) {
        self.on_click(&self.inbox.find, |app| {
            app.inbox.search.set_visible(true);
            app.inbox.search.grab_focus();
        });
        self.on_click(&self.inbox.threads, |app| {
            app.inbox.search.set_text("");
            app.inbox.search.set_visible(false);
            if app.inbox.ended.replace(false) {
                app.refresh_fleet();
            } else {
                app.render_inbox();
            }
        });
        self.on_click(&self.inbox.history, |app| {
            app.inbox.ended.set(!app.inbox.ended.get());
            app.inbox.menu.popdown();
            app.refresh_fleet();
        });
        let app = Rc::downgrade(self);
        self.inbox.search.connect_search_changed(move |_| {
            if let Some(app) = app.upgrade() {
                app.render_inbox();
            }
        });
        let app = Rc::downgrade(self);
        self.inbox.search.connect_stop_search(move |search| {
            search.set_text("");
            search.set_visible(false);
            if let Some(app) = app.upgrade() {
                app.inbox.find.grab_focus();
            }
        });
        let app = Rc::downgrade(self);
        self.inbox.search.connect_activate(move |_| {
            let Some(app) = app.upgrade() else {
                return;
            };
            let query = app.inbox.search.text().trim().to_lowercase();
            let instance = {
                let fleet = app.fleet.borrow();
                let drafts = app.inbox.draft_instances.borrow();
                fleet
                    .items
                    .iter()
                    .chain(drafts.values().filter(|_| !app.inbox.ended.get()))
                    .find(|instance| matches_query(instance, &query))
                    .cloned()
            };
            if let Some(instance) = instance {
                app.choose_thread(instance);
            } else if app.next_page.is_sensitive() && app.next_page.is_visible() {
                app.next_page.emit_clicked();
            }
        });
        let sidebar_keys = gtk::EventControllerKey::new();
        let split = self.split.downgrade();
        sidebar_keys.connect_key_pressed(move |_, key, _, _| {
            if key == gtk::gdk::Key::Escape
                && let Some(split) = split.upgrade()
                && split.is_collapsed()
                && split.shows_sidebar()
            {
                split.set_show_sidebar(false);
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        self.split.add_controller(sidebar_keys);
        let app = Rc::downgrade(self);
        self.split.connect_show_sidebar_notify(move |split| {
            if split.is_collapsed()
                && !split.shows_sidebar()
                && let Some(app) = app.upgrade()
            {
                app.queue_editor_focus();
            }
        });
        self.window.connect_close_request({
            let connection = self.inbox.connection.downgrade();
            move |_| {
                if let Some(connection) = connection.upgrade() {
                    connection.unparent();
                }
                gtk::glib::Propagation::Proceed
            }
        });
        if self.endpoint.text().is_empty() {
            let app = Rc::downgrade(self);
            gtk::glib::idle_add_local_once(move || {
                if let Some(app) = app.upgrade() {
                    app.open_connection_settings();
                }
            });
        }
    }

    pub(super) fn open_connection_settings(&self) {
        self.split.set_show_sidebar(true);
        self.inbox.connection.popup();
    }

    pub(super) fn refresh_draft_rows(self: &Rc<Self>) {
        if *self.inbox.draft_ids.borrow() != self.draft_thread_ids() {
            self.render_inbox();
        }
    }

    pub(super) fn render_inbox(self: &Rc<Self>) {
        let inbox = &self.inbox;
        let draft_ids = self.draft_thread_ids();
        let fleet = self.fleet.borrow();
        let selected = self.selected.borrow();
        {
            let mut drafts = inbox.draft_instances.borrow_mut();
            drafts.retain(|id, _| draft_ids.contains(id));
            for instance in fleet
                .items
                .iter()
                .chain(selected.iter())
                .filter(|instance| draft_ids.contains(&instance.id))
            {
                drafts.insert(instance.id.clone(), instance.clone());
            }
        }
        inbox.draft_ids.replace(draft_ids.clone());
        let draft_instances = inbox.draft_instances.borrow();
        let query = inbox.search.text().trim().to_lowercase();
        clear(&inbox.open_rows);
        clear(&inbox.draft_rows);
        let ended = inbox.ended.get();
        let mut count = 0;
        for instance in &fleet.items {
            if !matches_query(instance, &query) {
                continue;
            }
            if !ended && draft_ids.contains(&instance.id) {
                continue;
            }
            self.add_thread(&inbox.open_rows, instance, selected.as_ref());
            count += 1;
        }
        let mut drafts: Vec<_> = draft_instances.values().collect();
        drafts.sort_unstable_by(|left, right| {
            left.label
                .cmp(&right.label)
                .then_with(|| left.id.cmp(&right.id))
        });
        for instance in drafts
            .into_iter()
            .filter(|instance| !ended && matches_query(instance, &query))
        {
            self.add_thread(&inbox.draft_rows, instance, selected.as_ref());
            count += 1;
        }
        let show_drafts = inbox.draft_rows.first_child().is_some();
        inbox.draft_label.set_visible(show_drafts);
        inbox.draft_rows.set_visible(show_drafts);
        inbox.list_label.set_text(if ended {
            "Ended threads"
        } else {
            "Open threads"
        });
        navigation_label(
            &inbox.history,
            if ended {
                "Open threads"
            } else {
                "Ended threads"
            },
        );
        navigation_label(
            &self.next_page,
            if query.is_empty() {
                "Load more threads"
            } else {
                "Search next page"
            },
        );
        let status = if count > 0 {
            ""
        } else if fleet.next.is_some() {
            "No matches on loaded pages."
        } else if !query.is_empty() {
            "No matching threads."
        } else if ended {
            "No ended threads."
        } else {
            ""
        };
        set_status(&self.fleet_status, status, false);
        self.empty.set_visible(
            self.client.borrow().is_some()
                && selected.is_none()
                && fleet.items.is_empty()
                && !ended
                && self.new_instance.is_sensitive(),
        );
    }

    fn add_thread(
        self: &Rc<Self>,
        panel: &gtk::Box,
        instance: &Instance,
        selected: Option<&Instance>,
    ) {
        let button = instance_row(instance);
        if selected.is_some_and(|selected| selected.id == instance.id) {
            button.add_css_class("current");
        }
        let selected = instance.clone();
        self.on_click(&button, move |app| app.choose_thread(selected.clone()));
        panel.append(&button);
    }

    fn choose_thread(self: &Rc<Self>, selected: Instance) {
        self.restore_request.cancel();
        if self
            .selected
            .borrow()
            .as_ref()
            .is_some_and(|instance| instance.id == selected.id)
        {
            if self.split.is_collapsed() {
                self.split.set_show_sidebar(false);
            }
            self.focus_editor();
        } else {
            self.open_instance(selected);
        }
    }

    fn thread_path(&self) -> Option<PathBuf> {
        let deployment = self
            .meta
            .borrow()
            .as_ref()?
            .deployment
            .id
            .parse::<uuid::Uuid>()
            .ok()?;
        Some(
            self.connection
                .path
                .with_file_name(format!("coding-desktop-thread-{deployment}")),
        )
    }

    pub(super) fn save_thread(&self, instance: &Instance) {
        if instance.status == "ended" {
            return;
        }
        if let Some(path) = self.thread_path() {
            if let Some(parent) = path.parent().filter(|path| !path.as_os_str().is_empty()) {
                let _ = std::fs::create_dir_all(parent);
            }
            let _ = std::fs::write(path, &instance.id);
        }
    }

    pub(super) fn restore_selection(self: &Rc<Self>) {
        if !self.startup.replace(false)
            || self.inbox.ended.get()
            || self.selected.borrow().is_some()
        {
            return;
        }
        let explicit = self.connection.thread;
        let saved = self
            .thread_path()
            .and_then(|path| std::fs::read_to_string(path).ok())
            .and_then(|thread| thread.trim().parse::<uuid::Uuid>().ok());
        let fallback = self.fleet.borrow().items.first().cloned();
        let Some(client) = self.client.borrow().clone() else {
            return;
        };
        if explicit.or(saved).is_none() {
            if let Some(instance) = fallback {
                self.open_instance(instance);
            }
            return;
        }
        self.start(
            |app| &app.restore_request,
            async move {
                for id in [explicit, saved].into_iter().flatten() {
                    if let Ok(instance) = client.get::<Instance>(&format!("instances/{id}")).await
                        && (Some(id) == explicit || instance.status != "ended")
                        && instance.id == id.to_string()
                    {
                        return Ok(Some(instance));
                    }
                }
                Ok(fallback)
            },
            |app, result| {
                if app.selected.borrow().is_none()
                    && let Ok(Some(instance)) = result
                {
                    app.open_instance(instance);
                }
            },
        );
    }
}

fn section_label(name: &str) -> gtk::Label {
    let label = text(name);
    label.add_css_class("inbox-section");
    label
}

fn matches_query(instance: &Instance, query: &str) -> bool {
    let fields = format!(
        "{} {} {}",
        instance.label,
        instance.workspace,
        instance.node.label.as_deref().unwrap_or(&instance.node.id)
    )
    .to_lowercase();
    query.split_whitespace().all(|word| fields.contains(word))
}

fn instance_row(instance: &Instance) -> gtk::Button {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let glyph = gtk::Image::from_icon_name("utilities-terminal-symbolic");
    glyph.set_pixel_size(16);
    glyph.set_valign(gtk::Align::Start);
    glyph.add_css_class("thread-glyph");
    row.append(&glyph);
    let lines = gtk::Box::new(gtk::Orientation::Vertical, 2);
    lines.set_hexpand(true);
    let title = ellipsized(&instance.label);
    title.add_css_class("row-title");
    lines.append(&title);
    let location = instance.node.label.as_deref().unwrap_or(&instance.node.id);
    let host = location.rsplit_once('@').map_or(location, |(_, host)| host);
    let workspace = std::path::Path::new(&instance.workspace)
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("/");
    let meta = ellipsized(&format!("{workspace} · {host}"));
    meta.add_css_class("muted");
    lines.append(&meta);
    row.append(&lines);
    let status = if instance.reachability == "offline" {
        Some(("network-offline-symbolic", "Offline"))
    } else if instance.waiting_for_decision {
        Some(("dialog-question-symbolic", "Decision needed"))
    } else {
        None
    };
    if let Some((icon, label)) = status {
        let indicator = gtk::Image::from_icon_name(icon);
        indicator.set_pixel_size(12);
        indicator.add_css_class("thread-status");
        indicator.set_tooltip_text(Some(label));
        row.append(&indicator);
    }
    let button = gtk::Button::builder().child(&row).build();
    button.add_css_class("flat");
    button.add_css_class("fleet-item");
    button.set_tooltip_text(Some(&format!(
        "{} · {} · {}{}",
        instance.label,
        instance.workspace,
        host,
        status.map_or(String::new(), |(_, label)| format!(" · {label}"))
    )));
    button.update_property(&[gtk::accessible::Property::Label(&instance.label)]);
    button
}

fn ellipsized(label: &str) -> gtk::Label {
    gtk::Label::builder()
        .label(label)
        .xalign(0.0)
        .ellipsize(gtk::pango::EllipsizeMode::End)
        .build()
}

pub(super) fn navigation(icon: &str, label: &str) -> gtk::Button {
    let row = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let glyph = gtk::Image::from_icon_name(icon);
    glyph.set_pixel_size(14);
    row.append(&glyph);
    row.append(&ellipsized(label));
    let button = gtk::Button::builder().child(&row).build();
    button.add_css_class("flat");
    button.add_css_class("inbox-action");
    button.update_property(&[gtk::accessible::Property::Label(label)]);
    button
}

fn navigation_label(button: &gtk::Button, value: &str) {
    if let Some(label) = button
        .child()
        .and_then(|row| row.last_child())
        .and_downcast::<gtk::Label>()
    {
        label.set_text(value);
        button.update_property(&[gtk::accessible::Property::Label(value)]);
    }
}

pub(super) fn popover(child: &impl IsA<gtk::Widget>) -> gtk::Popover {
    let popup = gtk::Popover::builder()
        .has_arrow(false)
        .child(child)
        .build();
    popup.add_css_class("inbox-menu");
    popup
}

pub(super) fn icon_button(icon: &str, title: &str) -> gtk::Button {
    let button = gtk::Button::from_icon_name(icon);
    button.add_css_class("flat");
    button.set_tooltip_text(Some(title));
    button.update_property(&[gtk::accessible::Property::Label(title)]);
    button
}
