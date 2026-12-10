mod live;
mod managed;

use super::*;
use std::{collections::HashMap, time::Duration};
use wingman_client::{
    api::ApiFailure,
    coding::{Attachment, CodingState, PendingInput, ProjectLaunch, TurnReceipt, upload},
};

const EDITOR_BASE_HEIGHT: i32 = 28;

#[derive(Clone, Debug, Eq, Hash, PartialEq)]
struct Target {
    endpoint: String,
    deployment: String,
    instance: String,
}

#[derive(Default)]
struct Draft {
    text: String,
    attachments: Vec<Attachment>,
    pending: Option<PendingInput>,
    sending: bool,
    uploading: bool,
    error: Option<String>,
}

pub(super) struct Composer {
    pub container: gtk::Box,
    input: gtk::TextView,
    placeholder: gtk::Label,
    surface: gtk::Box,
    role: gtk::Label,
    input_frame: gtk::Overlay,
    input_scroll: gtk::ScrolledWindow,
    send: gtk::Button,
    model: gtk::Button,
    attach: gtk::Button,
    clear_files: gtk::Button,
    status: gtk::Label,
    project_receipt: gtk::Box,
    displayed_project: RefCell<Option<ProjectLaunch>>,
    attachments: gtk::Label,
    managed: managed::Managed,
    drafts: RefCell<HashMap<Target, Draft>>,
    state: RefCell<Option<CodingState>>,
    request: Request,
    read_error: RefCell<Option<String>>,
    live: live::Live,
}

impl Composer {
    pub fn new() -> Self {
        let container = gtk::Box::new(gtk::Orientation::Vertical, 6);
        container.set_visible(false);
        let input = gtk::TextView::builder()
            .wrap_mode(gtk::WrapMode::WordChar)
            .top_margin(7)
            .bottom_margin(7)
            .left_margin(8)
            .right_margin(8)
            .build();
        input.update_property(&[gtk::accessible::Property::Label("Message")]);
        let placeholder = text("Message this thread…");
        placeholder.set_halign(gtk::Align::Start);
        placeholder.set_valign(gtk::Align::Start);
        placeholder.set_margin_start(8);
        placeholder.set_margin_top(7);
        placeholder.set_can_target(false);
        placeholder.add_css_class("muted");
        let frame = gtk::ScrolledWindow::builder()
            .min_content_height(EDITOR_BASE_HEIGHT)
            .max_content_height(145)
            .hscrollbar_policy(gtk::PolicyType::Never)
            .vscrollbar_policy(gtk::PolicyType::External)
            .child(&input)
            .build();
        let editor = gtk::Overlay::new();
        editor.add_css_class("coding-input");
        editor.set_vexpand(true);
        editor.set_child(Some(&frame));
        editor.add_overlay(&placeholder);
        let send = inbox::icon_button("go-up-symbolic", "Send");
        send.add_css_class("coding-send");
        let model = gtk::Button::with_label("Model settings");
        model.add_css_class("flat");
        model.set_tooltip_text(Some("Change model and reasoning"));
        model.update_property(&[gtk::accessible::Property::Label("Model settings")]);
        let role = text("");
        role.set_wrap(false);
        role.set_ellipsize(gtk::pango::EllipsizeMode::End);
        role.add_css_class("composer-role");
        let attach = inbox::icon_button("list-add-symbolic", "Attach file");
        let clear_files = inbox::icon_button("edit-clear-symbolic", "Clear attachments");
        let status = text("");
        let project_receipt = gtk::Box::new(gtk::Orientation::Vertical, 3);
        let attachments = text("");
        let managed = managed::Managed::new();
        let live = live::Live::new();
        container.append(&managed.panel);
        container.append(&live.decisions);
        container.append(&status);
        container.append(&project_receipt);
        container.append(&buttons(&[&live.steer, &live.interrupt, &live.recover]));
        let surface = gtk::Box::new(gtk::Orientation::Vertical, 0);
        surface.add_css_class("coding-composer");
        surface.set_vexpand(false);
        surface.append(&editor);
        surface.append(&attachments);
        let actions = gtk::Box::new(gtk::Orientation::Horizontal, 4);
        actions.append(&attach);
        actions.append(&role);
        actions.append(&model);
        actions.append(&clear_files);
        actions.add_css_class("composer-toolbar");
        let spacer = gtk::Box::new(gtk::Orientation::Horizontal, 0);
        spacer.set_hexpand(true);
        actions.append(&spacer);
        actions.append(&send);
        surface.append(&actions);
        container.append(&surface);
        Self {
            container,
            input,
            placeholder,
            surface,
            role,
            input_frame: editor,
            input_scroll: frame,
            send,
            model,
            attach,
            clear_files,
            status,
            project_receipt,
            displayed_project: RefCell::default(),
            attachments,
            managed,
            drafts: RefCell::default(),
            state: RefCell::default(),
            request: Request::default(),
            read_error: RefCell::default(),
            live,
        }
    }

    fn message(&self) -> String {
        let buf = self.input.buffer();
        buf.text(&buf.start_iter(), &buf.end_iter(), false).into()
    }

    pub(super) fn activity(&self) -> &gtk::Box {
        &self.live.activity
    }
}

impl Desktop {
    pub(super) fn wire_coding(self: &Rc<Self>) {
        self.wire_live();
        self.wire_managed();
        self.on_click(&self.coding.send, Self::send_input);
        let send = self.coding.send.downgrade();
        let keys = gtk::EventControllerKey::new();
        keys.connect_key_pressed(move |_, key, _, modifiers| {
            if matches!(key, gtk::gdk::Key::Return | gtk::gdk::Key::KP_Enter)
                && modifiers.contains(gtk::gdk::ModifierType::CONTROL_MASK)
                && let Some(button) = send.upgrade()
                && button.is_sensitive()
            {
                button.emit_clicked();
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        self.coding.input.add_controller(keys);
        self.on_click(&self.coding.model, Self::open_model_settings);
        self.on_click(&self.coding.attach, Self::pick_attachment);
        self.on_click(&self.coding.clear_files, |app| {
            if let Some(target) = app.target() {
                app.coding
                    .drafts
                    .borrow_mut()
                    .entry(target)
                    .or_default()
                    .attachments
                    .clear();
                app.render_composer();
                app.refresh_draft_rows();
            }
        });
        let app = Rc::downgrade(self);
        self.coding.input.buffer().connect_changed(move |_| {
            if let Some(app) = app.upgrade() {
                app.render_composer();
                app.refresh_draft_rows();
            }
        });
        let app = Rc::downgrade(self);
        gtk::glib::timeout_add_local(Duration::from_secs(2), move || {
            let Some(app) = app.upgrade() else {
                return gtk::glib::ControlFlow::Break;
            };
            if app.coding.container.is_visible()
                && !app.coding.live.connected.get()
                && app.coding.request.pending.borrow().is_none()
            {
                app.refresh_coding();
            }
            gtk::glib::ControlFlow::Continue
        });
    }

    fn target(&self) -> Option<Target> {
        Some(Target {
            endpoint: self.client.borrow().as_ref()?.base.to_string(),
            deployment: self.meta.borrow().as_ref()?.deployment.id.clone(),
            instance: self.selected.borrow().as_ref()?.id.clone(),
        })
    }

    pub(super) fn draft_thread_ids(&self) -> std::collections::HashSet<String> {
        let (Some(client), Some(meta)) = (self.client.borrow().clone(), self.meta.borrow().clone())
        else {
            return Default::default();
        };
        let current = self.target();
        let mut ids = self
            .coding
            .drafts
            .borrow()
            .iter()
            .filter(|(target, draft)| {
                target.endpoint == client.base.as_str()
                    && target.deployment == meta.deployment.id
                    && (!draft.attachments.is_empty()
                        || draft.pending.is_some()
                        || current.as_ref() != Some(*target) && !draft.text.trim().is_empty())
            })
            .map(|(target, _)| target.instance.clone())
            .collect::<std::collections::HashSet<_>>();
        if let Some(target) = current
            && !self.coding.message().trim().is_empty()
        {
            ids.insert(target.instance);
        }
        ids
    }

    pub(super) fn save_draft(&self) {
        if let Some(target) = self.target() {
            self.coding
                .drafts
                .borrow_mut()
                .entry(target)
                .or_default()
                .text = self.coding.message();
        }
    }

    pub(super) fn focus_editor(&self) {
        if self.coding.input_frame.is_visible() {
            self.coding.input.grab_focus();
        }
    }

    pub(super) fn queue_editor_focus(self: &Rc<Self>) {
        let app = Rc::downgrade(self);
        gtk::glib::idle_add_local_once(move || {
            if let Some(app) = app.upgrade() {
                app.focus_editor();
            }
        });
    }

    pub(super) fn open_composer(self: &Rc<Self>) {
        self.coding.request.cancel();
        self.reset_live();
        self.reset_managed();
        self.coding.state.take();
        self.coding.read_error.take();
        let text = self
            .target()
            .and_then(|target| {
                self.coding
                    .drafts
                    .borrow()
                    .get(&target)
                    .map(|draft| draft.text.clone())
            })
            .unwrap_or_default();
        self.coding.input.buffer().set_text(&text);
        let supported = self
            .meta
            .borrow()
            .as_ref()
            .is_some_and(|meta| meta.capabilities.iter().any(|cap| cap == "coding_turns"));
        self.coding
            .container
            .set_visible(supported && self.target().is_some());
        self.sync_managed();
        self.render_composer();
        if self.coding.container.is_visible() {
            self.refresh_coding();
            self.subscribe_live();
        }
    }

    fn refresh_coding(self: &Rc<Self>) {
        let (Some(target), Some(client)) = (self.target(), self.client.borrow().clone()) else {
            return;
        };
        let path = format!("instances/{}/coding", target.instance);
        self.start(
            |app| &app.coding.request,
            async move { client.get::<CodingState>(&path).await },
            move |app, result| {
                if app.target().as_ref() != Some(&target) {
                    return;
                }
                match result {
                    Ok(state) => app.update_coding(state),
                    Err(error) => {
                        app.coding
                            .read_error
                            .replace(Some(format!("Coding state unavailable · {error:#}")));
                    }
                }
                app.render_composer();
            },
        );
    }

    fn update_coding(self: &Rc<Self>, state: CodingState) {
        self.coding.read_error.take();
        let mut previous = self.coding.state.borrow_mut();
        let changed = state
            .turn
            .as_ref()
            .filter(|turn| !matches!(turn.state.as_str(), "pending" | "running"))
            .is_some_and(|turn| {
                previous
                    .as_ref()
                    .and_then(|state| state.turn.as_ref())
                    .is_none_or(|old| {
                        old.request_id != turn.request_id
                            || old.state != turn.state
                            || old.output_entry_id != turn.output_entry_id
                    })
            });
        *previous = Some(state);
        drop(previous);
        self.sync_managed();
        self.show_decisions();
        if changed
            && self
                .transcript
                .borrow()
                .as_ref()
                .is_none_or(|page| page.next_cursor.is_none())
        {
            self.load_transcript(None);
        }
    }

    pub(super) fn render_composer(&self) {
        let target = self.target();
        let drafts = self.coding.drafts.borrow();
        let draft = target.as_ref().and_then(|target| drafts.get(target));
        let state = self.coding.state.borrow();
        let send_allowed = state
            .as_ref()
            .is_some_and(|state| state.actions.iter().any(|action| action == "send"));
        let direct = self.selected.borrow().as_ref().is_some_and(|instance| {
            matches!(
                instance.base_group.as_str(),
                "direct" | "wingman" | "coordinator"
            )
        });
        let pending = draft.is_some_and(|draft| draft.pending.is_some());
        let managed = self.managed_editor();
        let sending = draft.is_some_and(|draft| draft.sending);
        let uploading = draft.is_some_and(|draft| draft.uploading);
        let count = draft.map_or(0, |draft| draft.attachments.len());
        let activity = self.coding.read_error.borrow();
        let (status, error) = if sending {
            ("Sending…".to_owned(), false)
        } else if uploading {
            ("Uploading attachment…".to_owned(), false)
        } else if let Some(error) = draft
            .and_then(|draft| draft.error.as_ref())
            .or(activity.as_ref())
        {
            (error.clone(), true)
        } else if let Some(turn) =
            state
                .as_ref()
                .and_then(|state| state.turn.as_ref())
                .filter(|turn| {
                    turn.state == "uncertain"
                        || turn.error_code.is_some()
                        || turn.stop_reason.as_deref() == Some("cancelled")
                })
        {
            (
                format!(
                    "Turn {}{}",
                    if turn.stop_reason.as_deref() == Some("cancelled") {
                        "cancelled"
                    } else {
                        &turn.state
                    },
                    turn.error_code
                        .as_ref()
                        .map(|code| format!(" · {code}"))
                        .unwrap_or_default()
                ),
                turn.error_code.is_some(),
            )
        } else {
            (String::new(), false)
        };
        set_status(&self.coding.status, &status, error);
        self.render_project_receipt(
            state
                .as_ref()
                .and_then(|state| state.turn.as_ref())
                .and_then(|turn| turn.project_launch.as_ref()),
        );
        self.render_live_controls(state.as_ref(), target.as_ref());
        self.render_managed();
        let files = draft
            .map(|draft| {
                draft
                    .attachments
                    .iter()
                    .map(|file| file.filename.as_str())
                    .collect::<Vec<_>>()
                    .join(", ")
            })
            .unwrap_or_default();
        set_status(&self.coding.attachments, &files, false);
        let show_editor = (direct || send_allowed || pending || managed.is_some())
            && !self
                .selected
                .borrow()
                .as_ref()
                .is_some_and(|instance| instance.status == "ended");
        let lines = self.coding.input.buffer().line_count().clamp(1, 6);
        self.coding
            .input_scroll
            .set_min_content_height(EDITOR_BASE_HEIGHT + 21 * (lines - 1));
        self.coding.surface.set_visible(show_editor);
        self.coding.input_frame.set_visible(show_editor);
        self.coding
            .placeholder
            .set_visible(self.coding.message().is_empty());
        self.coding
            .input
            .set_editable(!pending && managed.is_none_or(|locked| !locked));
        self.coding
            .send
            .set_visible(direct || send_allowed || pending);
        let selected = self.selected.borrow();
        if let Some(instance) = selected.as_ref() {
            self.coding.role.set_text(
                instance
                    .template
                    .as_ref()
                    .and_then(|template| template.label.as_deref())
                    .or(instance.group.label.as_deref())
                    .unwrap_or(&instance.base_group),
            );
        }
        let tunable = selected.as_ref().filter(|instance| {
            matches!(instance.connector.as_str(), "codex" | "opencode")
                && instance.status != "ended"
        });
        self.coding.model.set_visible(direct && tunable.is_some());
        self.coding
            .model
            .set_sensitive(send_allowed && !pending && !sending && !uploading);
        if let Some(instance) = tunable {
            self.coding.model.set_label(&format!(
                "{} · {} · {}",
                tool_name(&instance.connector),
                wingman_client::coding::model_name(&instance.model),
                instance.effort
            ));
            if let Some(label) = self.coding.model.child().and_downcast::<gtk::Label>() {
                label.set_ellipsize(gtk::pango::EllipsizeMode::End);
                label.set_max_width_chars(31);
            }
        }
        if pending && !sending {
            if self.coding.send.label().as_deref() != Some("Recover send") {
                self.coding.send.set_label("Recover send");
                self.coding
                    .send
                    .update_property(&[gtk::accessible::Property::Label("Recover send")]);
            }
        } else if self.coding.send.icon_name().as_deref() != Some("go-up-symbolic") {
            self.coding.send.set_icon_name("go-up-symbolic");
            self.coding
                .send
                .update_property(&[gtk::accessible::Property::Label("Send")]);
        }
        self.coding.send.set_sensitive(
            !sending
                && !uploading
                && (pending
                    || send_allowed && (count > 0 || !self.coding.message().trim().is_empty())),
        );
        self.coding
            .attach
            .set_visible(direct || send_allowed || managed.is_some());
        self.coding.attach.set_sensitive(
            !pending && !uploading && count < 32 && managed.is_none_or(|locked| !locked),
        );
        self.coding.clear_files.set_visible(count > 0);
        self.coding
            .clear_files
            .set_sensitive(!pending && !uploading && managed.is_none_or(|locked| !locked));
    }

    fn render_project_receipt(&self, project: Option<&ProjectLaunch>) {
        let mut previous = self.coding.displayed_project.borrow_mut();
        if previous.as_ref() == project {
            return;
        }
        *previous = project.cloned();
        let receipt = &self.coding.project_receipt;
        while let Some(child) = receipt.first_child() {
            receipt.remove(&child);
        }
        if let Some(project) = project {
            let url = web_link(
                self.meta.borrow().as_ref(),
                "formation",
                &["projects", &project.project_id],
                &[],
            );
            receipt.append(&reference_row(
                &format!("Project created · {}", project.name),
                &project.project_id,
                url,
            ));
            receipt.append(&text(&project.delegation_status()));
        }
    }

    fn send_input(self: &Rc<Self>) {
        let (Some(target), Some(client)) = (self.target(), self.client.borrow().clone()) else {
            return;
        };
        self.save_draft();
        let mut drafts = self.coding.drafts.borrow_mut();
        let draft = drafts.entry(target.clone()).or_default();
        if draft.sending || draft.uploading {
            return;
        }
        let recovery = draft.pending.is_some();
        let input = draft
            .pending
            .get_or_insert_with(|| PendingInput::new(draft.text.clone(), draft.attachments.clone()))
            .clone();
        draft.sending = true;
        draft.error = None;
        drop(drafts);
        self.render_composer();
        let instance = target.instance.clone();
        let job = self.runtime.spawn(async move {
            if recovery {
                match input.receipt(&client, &instance).await {
                    Ok(receipt) => return Ok(receipt),
                    Err(error) if !matches!(error.downcast_ref::<ApiFailure>(), Some(e) if e.status == 404 && e.code == "unknown_turn") => return Err(error),
                    Err(_) => (),
                }
            }
            input.send(&client, &instance).await
        });
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            if let Some(app) = app.upgrade() {
                app.finish_send(target, result)
            }
        });
    }

    fn finish_send(self: &Rc<Self>, target: Target, result: Result<TurnReceipt>) {
        let current = self.target().as_ref() == Some(&target);
        let instance = target.instance.clone();
        let mut drafts = self.coding.drafts.borrow_mut();
        let draft = drafts.entry(target).or_default();
        draft.sending = false;
        let accepted = match result {
            Ok(receipt)
                if draft.pending.as_ref().is_some_and(|input| {
                    input.request_id.to_string() == receipt.request_id
                        && instance == receipt.instance_id
                }) =>
            {
                *draft = Draft::default();
                true
            }
            Ok(_) => {
                draft.error = Some("Hangar returned a different turn. Recover this send.".into());
                false
            }
            Err(error) => {
                let rejected = error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|e| (400..500).contains(&e.status));
                if rejected {
                    draft.pending = None
                }
                draft.error = Some(format!("{error:#}"));
                false
            }
        };
        drop(drafts);
        if current {
            if accepted {
                if let Some(state) = self.coding.state.borrow_mut().as_mut() {
                    state.actions.retain(|action| action != "send");
                }
                self.coding.input.buffer().set_text("");
                self.load_transcript(None);
            }
            self.render_composer();
            self.refresh_coding();
        }
    }

    fn pick_attachment(self: &Rc<Self>) {
        let Some(target) = self.target() else { return };
        let picker = gtk::FileDialog::builder()
            .title("Attach file")
            .modal(true)
            .build();
        let app = Rc::downgrade(self);
        picker.open(
            Some(&self.window),
            gtk::gio::Cancellable::NONE,
            move |result| {
                let Some(app) = app.upgrade() else {
                    return;
                };
                match result {
                    Ok(file) if app.target().as_ref() == Some(&target) => {
                        if let Some(path) = file.path() {
                            app.upload_attachment(target, path)
                        }
                    }
                    Err(error) if !error.matches(gtk::DialogError::Dismissed) => {
                        set_status(&app.coding.status, &error.to_string(), true);
                    }
                    _ => (),
                }
            },
        );
    }

    fn upload_attachment(self: &Rc<Self>, target: Target, path: PathBuf) {
        let config_path = self.connection.path.clone();
        let profile_name = self.connection.profile.clone();
        self.save_draft();
        let mut drafts = self.coding.drafts.borrow_mut();
        let draft = drafts.entry(target.clone()).or_default();
        if draft.uploading || draft.pending.is_some() {
            return;
        }
        draft.uploading = true;
        draft.error = None;
        drop(drafts);
        self.render_composer();
        let job = self.runtime.spawn(async move {
            let service = Service::FileStore;
            let config = profile::load(&config_path, &profile_name, service)?;
            let endpoint = profile::resolve_endpoint(
                None,
                std::env::var(service.environment_key()).ok().as_deref(),
                config.url.as_deref(),
            )
            .context("Configure File Store in the Wingman profile")?;
            let client = ServiceClient::new(&endpoint, service, config.ca_file.as_deref())?;
            client.connect().await?;
            upload(&client, &path).await
        });
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            let Some(app) = app.upgrade() else {
                return;
            };
            let current = app.target().as_ref() == Some(&target);
            let mut drafts = app.coding.drafts.borrow_mut();
            let draft = drafts.entry(target).or_default();
            draft.uploading = false;
            match result {
                Ok(file) => draft.attachments.push(file),
                Err(error) => draft.error = Some(format!("Attachment failed · {error:#}")),
            }
            drop(drafts);
            if current {
                app.render_composer();
                app.refresh_draft_rows();
            }
        });
    }
}
