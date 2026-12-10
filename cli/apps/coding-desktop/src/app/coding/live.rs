use super::*;
use tokio::{sync::watch, time::sleep};
use uuid::Uuid;
use wingman_client::coding::{CodingSnapshot, Decision, answer, control, events};

#[derive(Clone)]
enum Action {
    Steer { turn_id: String, text: String },
    Interrupt { turn_id: String },
    Answer { decision: Decision, choice: String },
}

struct Pending {
    id: Uuid,
    action: Action,
    sending: bool,
}

#[derive(Clone, Default)]
struct Update {
    last: Option<CodingSnapshot>,
    error: Option<String>,
    revision: u64,
}

#[derive(PartialEq, Eq)]
struct DecisionView {
    id: String,
    closed: bool,
    choice: Option<String>,
}

pub(super) struct Live {
    pub activity: gtk::Box,
    work: gtk::Box,
    working: gtk::Label,
    pub decisions: gtk::Box,
    pub steer: gtk::Button,
    pub interrupt: gtk::Button,
    pub recover: gtk::Button,
    pub connected: Cell<bool>,
    displayed_text: RefCell<String>,
    scroll: gtk::Box,
    stream_status: gtk::Label,
    action_status: gtk::Label,
    slot: Request,
    pending: RefCell<HashMap<Target, Pending>>,
    notices: RefCell<HashMap<Target, (String, bool)>>,
    rendered: RefCell<Option<Vec<DecisionView>>>,
}

impl Live {
    pub(super) fn new() -> Self {
        let activity = gtk::Box::new(gtk::Orientation::Vertical, 4);
        let decisions = gtk::Box::new(gtk::Orientation::Vertical, 10);
        let work = gtk::Box::new(gtk::Orientation::Vertical, 4);
        let working = text("");
        working.add_css_class("muted");
        let scroll = gtk::Box::new(gtk::Orientation::Vertical, 6);
        scroll.update_property(&[gtk::accessible::Property::Label("Live output")]);
        scroll.set_visible(false);
        let stream_status = text("");
        stream_status.add_css_class("muted");
        let action_status = text("");
        activity.append(&stream_status);
        activity.append(&action_status);
        activity.append(&work);
        activity.append(&working);
        activity.append(&scroll);
        let steer = gtk::Button::with_label("Steer turn");
        let interrupt = gtk::Button::with_label("Interrupt turn");
        let recover = gtk::Button::with_label("Recover action");
        Self {
            activity,
            work,
            working,
            decisions,
            steer,
            interrupt,
            recover,
            connected: Cell::new(false),
            displayed_text: RefCell::default(),
            scroll,
            stream_status,
            action_status,
            slot: Request::default(),
            pending: RefCell::default(),
            notices: RefCell::default(),
            rendered: RefCell::default(),
        }
    }
}

impl Desktop {
    pub(super) fn wire_live(self: &Rc<Self>) {
        self.on_click(&self.coding.live.steer, |app| app.turn_action(true));
        self.on_click(&self.coding.live.interrupt, |app| app.turn_action(false));
        self.on_click(&self.coding.live.recover, |app| app.submit_action(None));
    }

    pub(super) fn reset_live(&self) {
        let live = &self.coding.live;
        live.slot.cancel();
        live.connected.set(false);
        live.rendered.take();
        live.scroll.set_visible(false);
        live.displayed_text.borrow_mut().clear();
        clear(&live.scroll);
        clear(&live.work);
        set_status(&live.working, "", false);
        set_status(&live.stream_status, "", false);
        set_status(&live.action_status, "", false);
        clear(&live.decisions);
    }

    pub(super) fn subscribe_live(self: &Rc<Self>) {
        let (Some(target), Some(client)) = (self.target(), self.client.borrow().clone()) else {
            return;
        };
        let supported = self.meta.borrow().as_ref().is_some_and(|meta| {
            meta.capabilities
                .iter()
                .any(|capability| capability == "coding_turns")
        });
        if !supported {
            return;
        }
        let generation = self.coding.live.slot.cancel();
        let instance = target.instance.clone();
        let (outbox, mut inbox) = watch::channel(Update::default());
        let stream = self.runtime.spawn(async move {
            let mut delay = 1;
            let mut revision = 0;
            loop {
                let mut received = false;
                let result = events(&client, &instance, |snapshot| {
                    received = true;
                    revision += 1;
                    outbox.send_replace(Update {
                        last: Some(snapshot),
                        error: None,
                        revision,
                    });
                })
                .await;
                if outbox.is_closed() {
                    break;
                }
                if received {
                    delay = 1;
                }
                let message = match result {
                    Ok(()) => "Live stream disconnected".to_owned(),
                    Err(error) => format!("Live stream unavailable · {error:#}"),
                };
                outbox.send_modify(|update| update.error = Some(message));
                sleep(Duration::from_secs(delay)).await;
                delay = (delay * 2).min(16);
            }
        });
        self.coding
            .live
            .slot
            .pending
            .replace(Some(stream.abort_handle()));
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let mut seen = 0;
            while inbox.changed().await.is_ok() {
                let Some(app) = app.upgrade() else {
                    break;
                };
                if app.coding.live.slot.generation.get() != generation
                    || app.target().as_ref() != Some(&target)
                {
                    break;
                }
                let update = inbox.borrow_and_update().clone();
                let live = &app.coding.live;
                live.connected.set(update.error.is_none());
                set_status(
                    &live.stream_status,
                    update.error.as_deref().unwrap_or(""),
                    update.error.is_some(),
                );
                if let Some(snapshot) = update.last.filter(|_| update.revision != seen) {
                    seen = update.revision;
                    if update.error.is_none() {
                        app.coding.request.cancel();
                    }
                    let in_progress =
                        snapshot.state.turn.as_ref().is_some_and(|turn| {
                            matches!(turn.state.as_str(), "pending" | "running")
                        });
                    let at_latest = app
                        .transcript
                        .borrow()
                        .as_ref()
                        .is_none_or(|page| page.next_cursor.is_none());
                    if let Some(summary) =
                        snapshot.work.as_ref().filter(|_| in_progress && at_latest)
                    {
                        app.show_work_evidence(summary, &live.work);
                    }
                    set_status(
                        &live.working,
                        if in_progress && at_latest {
                            snapshot
                                .work
                                .as_ref()
                                .and_then(|summary| summary.current.as_deref())
                                .unwrap_or("Working…")
                        } else {
                            ""
                        },
                        false,
                    );
                    let visible = in_progress && at_latest && !snapshot.text.is_empty();
                    if visible && *live.displayed_text.borrow() != snapshot.text {
                        clear(&live.scroll);
                        reply::append_reply(&live.scroll, &snapshot.text, &[], None);
                        live.displayed_text.replace(snapshot.text);
                    }
                    live.scroll.set_visible(visible);
                    app.update_coding(snapshot.state);
                }
                app.render_composer();
            }
        });
    }

    pub(super) fn render_live_controls(
        &self,
        state: Option<&CodingState>,
        target: Option<&Target>,
    ) {
        let live = &self.coding.live;
        let pending = live.pending.borrow();
        let action = target.and_then(|target| pending.get(target));
        let offers =
            |name: &str| state.is_some_and(|state| state.actions.iter().any(|value| value == name));
        live.steer.set_visible(offers("steer"));
        live.steer
            .set_sensitive(action.is_none() && !self.coding.message().trim().is_empty());
        live.interrupt.set_visible(offers("interrupt"));
        live.interrupt.set_sensitive(action.is_none());
        live.recover.set_visible(action.is_some());
        live.recover
            .set_sensitive(action.is_some_and(|action| !action.sending));
        live.recover
            .set_label(if action.is_some_and(|action| action.sending) {
                "Submitting action…"
            } else {
                "Recover action"
            });
        let notices = live.notices.borrow();
        let notice = target.and_then(|target| notices.get(target));
        set_status(
            &live.action_status,
            notice.map(|(text, _)| text.as_str()).unwrap_or(""),
            notice.is_some_and(|(_, error)| *error),
        );
    }

    pub(super) fn show_decisions(self: &Rc<Self>) {
        let live = &self.coding.live;
        let state = self.coding.state.borrow();
        let Some(state) = state.as_ref() else {
            return;
        };
        let enabled = state.actions.iter().any(|action| action == "answer")
            && self
                .target()
                .is_some_and(|target| !live.pending.borrow().contains_key(&target));
        let views = state
            .requests
            .iter()
            .map(|request| DecisionView {
                id: request.id.clone(),
                closed: request.closed,
                choice: request.choice.clone(),
            })
            .collect::<Vec<_>>();
        live.decisions
            .set_sensitive(enabled || state.requests.iter().all(|request| request.closed));
        if live.rendered.borrow().as_ref() == Some(&views) {
            return;
        }
        live.rendered.replace(Some(views));
        clear(&live.decisions);
        for request in state.requests.iter().filter(|request| !request.closed) {
            let panel = decision_row(self, request);
            live.decisions.append(&panel);
        }
        let closed = state.requests.iter().filter(|request| request.closed);
        let archive = gtk::Box::new(gtk::Orientation::Vertical, 4);
        for request in closed {
            archive.append(&decision_row(self, request));
        }
        if archive.first_child().is_some() {
            let details = gtk::Expander::builder()
                .label("Past decisions")
                .child(&archive)
                .build();
            details.add_css_class("muted");
            live.decisions.append(&details);
        }
    }

    fn turn_action(self: &Rc<Self>, steer: bool) {
        let (Some(target), Some(state)) = (self.target(), self.coding.state.borrow().clone())
        else {
            return;
        };
        let Some(turn) = state.turn else {
            return;
        };
        let name = if steer { "steer" } else { "interrupt" };
        if !state.actions.iter().any(|action| action == name) {
            return;
        }
        let action = if steer {
            self.save_draft();
            let text = self.coding.message();
            if text.trim().is_empty() {
                return;
            }
            Action::Steer {
                turn_id: turn.request_id,
                text,
            }
        } else {
            Action::Interrupt {
                turn_id: turn.request_id,
            }
        };
        self.submit_action(Some((target, action)));
    }

    fn submit_action(self: &Rc<Self>, intent: Option<(Target, Action)>) {
        let (Some(target), Some(client)) = (self.target(), self.client.borrow().clone()) else {
            return;
        };
        let live = &self.coding.live;
        let mut pending = live.pending.borrow_mut();
        if let Some((captured, action)) = intent {
            if captured != target || pending.contains_key(&target) {
                return;
            }
            pending.insert(
                target.clone(),
                Pending {
                    id: Uuid::new_v4(),
                    action,
                    sending: false,
                },
            );
        }
        let Some(request) = pending.get_mut(&target) else {
            return;
        };
        if request.sending {
            return;
        }
        request.sending = true;
        let id = request.id;
        let action = request.action.clone();
        drop(pending);
        live.notices.borrow_mut().remove(&target);
        self.render_composer();
        self.show_decisions();
        let instance = target.instance.clone();
        let worker_action = action.clone();
        let job = self.runtime.spawn(async move {
            match worker_action {
                Action::Steer { turn_id, text } => {
                    let receipt = control(&client, &instance, &turn_id, id, Some(&text)).await?;
                    if receipt.instance_id != instance
                        || receipt.request_id != turn_id
                        || receipt.action != "steer"
                    {
                        anyhow::bail!("Hangar returned a different turn control");
                    }
                    Ok((
                        format!("Steer · {}", receipt.state),
                        receipt.state != "delivered",
                        None,
                    ))
                }
                Action::Interrupt { turn_id } => {
                    let receipt = control(&client, &instance, &turn_id, id, None).await?;
                    if receipt.instance_id != instance
                        || receipt.request_id != turn_id
                        || receipt.action != "interrupt"
                    {
                        anyhow::bail!("Hangar returned a different turn control");
                    }
                    Ok((
                        format!("Interrupt · {}", receipt.state),
                        !matches!(receipt.state.as_str(), "requested" | "delivered"),
                        None,
                    ))
                }
                Action::Answer { decision, choice } => {
                    let delivered = answer(&client, &instance, &decision, id, &choice).await?;
                    if delivered.id != decision.id
                        || delivered.request_id != decision.request_id
                        || !delivered.closed
                    {
                        anyhow::bail!("Hangar returned a different decision");
                    }
                    Ok(("Answer recorded".into(), false, Some(delivered)))
                }
            }
        });
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let response = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            let Some(app) = app.upgrade() else {
                return;
            };
            let live = &app.coding.live;
            let current = app.target().as_ref() == Some(&target);
            let mut pending = live.pending.borrow_mut();
            let mut clear_input = false;
            let notice = match response {
                Ok((notice, attention, decision)) => {
                    pending.remove(&target);
                    if current
                        && let Some(decision) = decision
                        && let Some(state) = app.coding.state.borrow_mut().as_mut()
                        && let Some(item) = state
                            .requests
                            .iter_mut()
                            .find(|item| item.id == decision.id)
                    {
                        *item = decision;
                    }
                    if !attention
                        && let Action::Steer { text, .. } = action
                        && let Some(draft) = app.coding.drafts.borrow_mut().get_mut(&target)
                        && draft.text == text
                    {
                        draft.text.clear();
                        clear_input = current && app.coding.message() == text;
                    }
                    (notice, attention)
                }
                Err(error) => {
                    if error
                        .downcast_ref::<ApiFailure>()
                        .is_some_and(|e| (400..500).contains(&e.status))
                    {
                        pending.remove(&target);
                    } else if let Some(action) = pending.get_mut(&target) {
                        action.sending = false;
                    }
                    (format!("{error:#}"), true)
                }
            };
            drop(pending);
            live.notices.borrow_mut().insert(target, notice);
            if current {
                if clear_input {
                    app.coding.input.buffer().set_text("");
                }
                app.render_composer();
                app.show_decisions();
                app.refresh_coding();
            }
        });
    }
}

fn decision_row(app: &Rc<Desktop>, request: &Decision) -> gtk::Box {
    let panel = gtk::Box::new(gtk::Orientation::Vertical, 5);
    let title = text(&request.prompt.title);
    title.add_css_class("row-title");
    panel.append(&title);
    panel.append(&text(&request.prompt.detail));
    if request.closed {
        let outcome = request.choice.as_ref().map_or("Closed", |choice| {
            request
                .prompt
                .choices
                .iter()
                .find(|offered| offered.id == *choice)
                .map(|offered| offered.label.as_str())
                .unwrap_or(choice)
        });
        panel.append(&text(&format!("Decision · {outcome}")));
        return panel;
    }
    let Some(target) = app.target() else {
        return panel;
    };
    let choices = gtk::FlowBox::builder()
        .selection_mode(gtk::SelectionMode::None)
        .max_children_per_line(4)
        .column_spacing(4)
        .row_spacing(4)
        .build();
    for choice in &request.prompt.choices {
        let button = gtk::Button::with_label(&choice.label);
        let (target, decision, choice) = (target.clone(), request.clone(), choice.id.clone());
        app.on_click(&button, move |app| {
            app.submit_action(Some((
                target.clone(),
                Action::Answer {
                    decision: decision.clone(),
                    choice: choice.clone(),
                },
            )))
        });
        choices.insert(&button, -1);
    }
    panel.append(&choices);
    if request.prompt.allow_text {
        let field = gtk::Entry::builder()
            .placeholder_text("Type an answer")
            .hexpand(true)
            .build();
        field.update_property(&[gtk::accessible::Property::Label("Answer text")]);
        let button = gtk::Button::with_label("Submit answer");
        let decision = request.clone();
        app.on_click(&button, {
            let field = field.clone();
            move |app| {
                let choice = field.text().to_string();
                if !choice.trim().is_empty() {
                    app.submit_action(Some((
                        target.clone(),
                        Action::Answer {
                            decision: decision.clone(),
                            choice,
                        },
                    )));
                }
            }
        });
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 5);
        row.append(&field);
        row.append(&button);
        panel.append(&row);
    }
    panel
}
