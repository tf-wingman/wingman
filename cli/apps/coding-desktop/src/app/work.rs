use super::*;
use wingman_client::coding::work::{WorkReport, WorkSummary, read_work, state_label};

pub(super) struct WorkRow {
    pub widget: gtk::Expander,
    content: gtk::Box,
    app: std::rc::Weak<Desktop>,
    instance: String,
    request: String,
    report: RefCell<Option<WorkReport>>,
    files: RefCell<HashMap<String, gtk::Expander>>,
    reveal: RefCell<Option<String>>,
    loading: Cell<bool>,
    revision: Cell<u64>,
    rendered: Cell<u64>,
}

impl WorkRow {
    pub(super) fn new(app: &Rc<Desktop>, instance: String, request: String) -> Rc<Self> {
        let content = gtk::Box::new(gtk::Orientation::Vertical, 4);
        let widget = gtk::Expander::builder().child(&content).build();
        widget.add_css_class("coding-work");
        let row = Rc::new(Self {
            widget,
            content,
            app: Rc::downgrade(app),
            instance,
            request,
            report: RefCell::default(),
            files: RefCell::default(),
            reveal: RefCell::default(),
            loading: Cell::new(false),
            revision: Cell::new(1),
            rendered: Cell::new(0),
        });
        let weak = Rc::downgrade(&row);
        row.widget.connect_expanded_notify(move |widget| {
            if widget.is_expanded()
                && let Some(row) = weak.upgrade()
            {
                row.load();
            }
        });
        row
    }

    pub(super) fn update(self: &Rc<Self>, summary: &WorkSummary) {
        self.widget.set_label(Some(&summary.label()));
        if summary.failed == 0 {
            self.widget.remove_css_class("coding-error");
        } else {
            self.widget.add_css_class("coding-error");
        }
        self.revision.set(self.revision.get() + 1);
        if self.widget.is_expanded() {
            self.load();
        }
    }

    pub(super) fn place(&self, parent: &gtk::Box) {
        if self.widget.parent().as_ref() == Some(parent.upcast_ref()) {
            return;
        }
        if let Some(container) = self.widget.parent().and_downcast::<gtk::Box>() {
            container.remove(&self.widget);
        }
        parent.append(&self.widget);
    }

    pub(super) fn reveal(&self, path: String) {
        self.reveal.replace(Some(path));
        self.widget.set_expanded(true);
        self.reveal_file();
    }

    fn reveal_file(&self) {
        if let Some(path) = self.reveal.borrow().as_ref()
            && let Some(file) = self.files.borrow().get(path)
        {
            file.set_expanded(true);
            file.grab_focus();
        } else {
            return;
        }
        self.reveal.take();
    }

    fn load(self: &Rc<Self>) {
        if self.loading.get() || self.rendered.get() == self.revision.get() {
            return;
        }
        let Some(app) = self.app.upgrade() else {
            return;
        };
        let Some(client) = app.client.borrow().clone() else {
            return;
        };
        let (instance, request) = (self.instance.clone(), self.request.clone());
        let pending = app
            .runtime
            .spawn(async move { read_work(&client, &instance, &request).await });
        let weak = Rc::downgrade(self);
        let revision = self.revision.get();
        self.loading.set(true);
        if self.content.first_child().is_none() {
            self.content.append(&text("Loading work…"));
        }
        gtk::glib::spawn_future_local(async move {
            let response = pending.await;
            let Some(row) = weak.upgrade() else { return };
            row.loading.set(false);
            row.rendered.set(revision);
            match response {
                Ok(Ok(Some(report))) => row.render(report),
                Ok(Ok(None)) => row.note("Work evidence is unavailable."),
                _ => {
                    row.note("Could not load work evidence.");
                    let retry = gtk::Button::with_label("Retry");
                    retry.add_css_class("flat");
                    retry.set_halign(gtk::Align::Start);
                    let weak = Rc::downgrade(&row);
                    retry.connect_clicked(move |_| {
                        if let Some(row) = weak.upgrade() {
                            row.rendered.set(0);
                            row.load();
                        }
                    });
                    row.content.append(&retry);
                }
            }
            if row.widget.is_expanded() && revision != row.revision.get() {
                row.load();
            }
        });
    }

    fn note(&self, message: &str) {
        clear(&self.content);
        self.report.take();
        self.files.borrow_mut().clear();
        self.content.append(&text(message));
    }

    fn render(&self, report: WorkReport) {
        if self.report.borrow().as_ref() == Some(&report) {
            return;
        }
        let mut expanded = std::collections::HashSet::new();
        let mut child = self.content.first_child();
        while let Some(widget) = child {
            child = widget.next_sibling();
            if let Ok(item) = widget.downcast::<gtk::Expander>()
                && item.is_expanded()
            {
                expanded.insert(item.widget_name());
            }
        }
        clear(&self.content);
        self.files.borrow_mut().clear();
        for item in &report.items {
            if item.kind == "command" {
                let key = format!("{}:command", item.id);
                let label = format!("{}  ·  {}", item.command_label(), item.command_status());
                let excerpt = item
                    .output
                    .as_deref()
                    .unwrap_or("No output excerpt available.");
                self.content
                    .append(&work_detail(&key, &label, excerpt, false, &expanded));
            } else {
                if item.files.is_empty() {
                    self.content.append(&text(&format!(
                        "File operation · {}",
                        state_label(&item.state)
                    )));
                }
                for file in &item.files {
                    let key = format!("{}:{}", item.id, file.path);
                    let label = format!("{}  ·  {}", file.path, item.file_status(file));
                    let excerpt = file.diff.as_deref().unwrap_or("No diff excerpt available.");
                    let widget = work_detail(&key, &label, excerpt, true, &expanded);
                    self.content.append(&widget);
                    self.files
                        .borrow_mut()
                        .entry(file.path.clone())
                        .or_insert(widget);
                }
                if item.omitted_files > 0 {
                    self.content
                        .append(&text(&format!("{} paths omitted", item.omitted_files)));
                }
            }
        }
        self.report.replace(Some(report));
        self.reveal_file();
    }
}

fn work_detail(
    key: &str,
    title: &str,
    excerpt: &str,
    diff: bool,
    expanded: &std::collections::HashSet<gtk::glib::GString>,
) -> gtk::Expander {
    let line = text(title);
    line.add_css_class("monospace");
    line.set_tooltip_text(Some(title));
    let content = gtk::Box::new(gtk::Orientation::Vertical, 0);
    content.add_css_class("coding-excerpt");
    for value in excerpt.lines() {
        let line = text(value);
        line.set_selectable(true);
        line.set_wrap(false);
        line.add_css_class("monospace");
        if diff && value.starts_with('+') {
            line.add_css_class("coding-added");
        }
        if diff && value.starts_with('-') {
            line.add_css_class("coding-error");
        }
        content.append(&line);
    }
    let scroll = gtk::ScrolledWindow::builder()
        .propagate_natural_height(true)
        .max_content_height(300)
        .child(&content)
        .build();
    let body = gtk::Box::new(gtk::Orientation::Vertical, 2);
    body.append(&scroll);
    let copy = gtk::Button::with_label("Copy excerpt");
    copy.add_css_class("flat");
    copy.set_halign(gtk::Align::Start);
    let excerpt = excerpt.to_owned();
    copy.connect_clicked(move |button| button.clipboard().set_text(&excerpt));
    body.append(&copy);
    let widget = gtk::Expander::builder()
        .label_widget(&line)
        .child(&body)
        .expanded(expanded.contains(key))
        .build();
    widget.set_widget_name(key);
    widget
}

impl Desktop {
    pub(super) fn show_work_evidence(
        self: &Rc<Self>,
        summary: &WorkSummary,
        parent: &gtk::Box,
    ) -> Option<gtk::Expander> {
        let instance = self.selected.borrow().as_ref()?.id.clone();
        let row = self
            .work_rows
            .borrow_mut()
            .entry(summary.request_id.clone())
            .or_insert_with(|| WorkRow::new(self, instance, summary.request_id.clone()))
            .clone();
        row.place(parent);
        row.update(summary);
        Some(row.widget.clone())
    }
}
