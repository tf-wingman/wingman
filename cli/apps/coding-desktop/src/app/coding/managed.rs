use super::*;
use uuid::Uuid;
use wingman_client::coding::directory;
use wingman_client::formation::{
    ProjectRequest, Question, Task, annotate, change_task, request_project,
};

#[derive(Clone, Eq, Hash, PartialEq)]
enum Work {
    Project(String),
    Task(String),
}

#[derive(Clone, Eq, Hash, PartialEq)]
struct Scope {
    target: Target,
    work: Work,
}

enum Details {
    Project(Page<ProjectRequest>),
    Task(Task, Vec<Question>),
}

#[derive(Clone)]
enum Operation {
    Project {
        comment: String,
        attachments: Vec<Attachment>,
    },
    Note {
        comment: String,
        attachments: Vec<Attachment>,
        question: Option<String>,
    },
    Change {
        reason: String,
        interruption: Option<String>,
    },
}

struct Pending {
    key: Uuid,
    client: ServiceClient,
    operation: Operation,
    sending: bool,
}

pub(super) struct Managed {
    pub panel: gtk::Box,
    heading: gtk::Box,
    status: gtk::Label,
    questions: gtk::MenuButton,
    question_selected: RefCell<Option<String>>,
    question_text: gtk::Label,
    question_choices: RefCell<Vec<String>>,
    project_requests: gtk::Box,
    requests: gtk::Expander,
    more: gtk::Button,
    refresh: gtk::Button,
    comment: gtk::Button,
    answer: gtk::Button,
    stop: gtk::Button,
    resume: gtk::Button,
    recover: gtk::Button,
    scope: RefCell<Option<Scope>>,
    client: RefCell<Option<ServiceClient>>,
    details: RefCell<Option<Details>>,
    read: Request,
    view_next: RefCell<Option<String>>,
    active_receipt: RefCell<Option<ProjectRequest>>,
    observed: RefCell<Option<String>>,
    notice: RefCell<HashMap<Scope, (String, bool)>>,
    pending: RefCell<HashMap<Scope, Pending>>,
}

impl Managed {
    pub(super) fn new() -> Self {
        let panel = gtk::Box::new(gtk::Orientation::Vertical, 6);
        panel.set_visible(false);
        let heading = gtk::Box::new(gtk::Orientation::Vertical, 0);
        let status = text("");
        let questions = gtk::MenuButton::builder()
            .label("Choose Task question")
            .build();
        let project_requests = gtk::Box::new(gtk::Orientation::Vertical, 7);
        let requests = gtk::Expander::new(Some("Project requests"));
        requests.set_child(Some(
            &gtk::ScrolledWindow::builder()
                .propagate_natural_height(true)
                .max_content_height(130)
                .hscrollbar_policy(gtk::PolicyType::Never)
                .child(&project_requests)
                .build(),
        ));
        let more = gtk::Button::with_label("Older requests");
        let refresh = gtk::Button::with_label("Refresh work");
        let comment = gtk::Button::with_label("Comment on Task");
        let answer = gtk::Button::with_label("Answer Task question");
        let stop = gtk::Button::with_label("Stop Task");
        let resume = gtk::Button::with_label("Resume Task");
        let recover = gtk::Button::with_label("Recover Formation command");
        panel.append(&heading);
        panel.append(&status);
        panel.append(&requests);
        panel.append(&questions);
        let question_text = text("");
        question_text.set_selectable(true);
        panel.append(&question_text);
        let actions = gtk::FlowBox::builder()
            .selection_mode(gtk::SelectionMode::None)
            .max_children_per_line(4)
            .column_spacing(5)
            .row_spacing(4)
            .build();
        for button in [&refresh, &more, &comment, &answer, &stop, &resume, &recover] {
            actions.insert(button, -1);
            button.set_visible(false);
        }
        panel.append(&actions);
        Self {
            panel,
            heading,
            status,
            questions,
            question_selected: RefCell::default(),
            question_text,
            question_choices: RefCell::default(),
            project_requests,
            requests,
            more,
            refresh,
            comment,
            answer,
            stop,
            resume,
            recover,
            scope: RefCell::default(),
            client: RefCell::default(),
            details: RefCell::default(),
            read: Request::default(),
            view_next: RefCell::default(),
            active_receipt: RefCell::default(),
            observed: RefCell::default(),
            notice: RefCell::default(),
            pending: RefCell::default(),
        }
    }
}

impl Desktop {
    pub(super) fn wire_managed(self: &Rc<Self>) {
        let ui = &self.coding.managed;
        self.on_click(&ui.refresh, |app| app.load_work(None));
        self.on_click(&ui.more, |app| {
            let cursor = app.coding.managed.view_next.borrow().clone();
            if cursor.is_some() {
                app.load_work(cursor)
            }
        });
        self.on_click(&ui.comment, |app| app.post_content(false));
        self.on_click(&ui.answer, |app| app.post_content(true));
        self.on_click(&ui.stop, |app| app.change_prompt(false));
        self.on_click(&ui.resume, |app| app.change_prompt(true));
        self.on_click(&ui.recover, |app| app.submit_work(None));
        let app = Rc::downgrade(self);
        self.coding.input.buffer().connect_changed(move |_| {
            if let Some(app) = app.upgrade() {
                app.render_managed()
            }
        });
        let app = Rc::downgrade(self);
        gtk::glib::timeout_add_local(Duration::from_secs(4), move || {
            let Some(app) = app.upgrade() else {
                return gtk::glib::ControlFlow::Break;
            };
            let ui = &app.coding.managed;
            if ui.read.pending.borrow().is_none() && ui.client.borrow().is_some() {
                let work = ui.scope.borrow().as_ref().map(|scope| scope.work.clone());
                match work {
                    Some(Work::Project(_)) => {
                        let receipt = ui.active_receipt.borrow().clone();
                        if let Some(receipt) = receipt.filter(request_active) {
                            app.refresh_project_receipt(receipt.request_id);
                        }
                    }
                    Some(Work::Task(_)) => app.load_work(None),
                    None => (),
                }
            }
            gtk::glib::ControlFlow::Continue
        });
    }

    pub(super) fn reset_managed(&self) {
        let ui = &self.coding.managed;
        ui.read.cancel();
        ui.scope.take();
        ui.client.take();
        ui.details.take();
        ui.view_next.take();
        ui.question_choices.borrow_mut().clear();
        ui.question_selected.take();
        ui.questions.set_popover(gtk::Popover::NONE);
        ui.active_receipt.take();
        ui.observed.take();
        ui.panel.set_visible(false);
        clear(&ui.heading);
        clear(&ui.project_requests);
    }

    pub(super) fn sync_managed(self: &Rc<Self>) {
        let scope = self.target().and_then(|target| {
            let selection = self.selected.borrow();
            let instance = selection.as_ref()?;
            let work = match instance.base_group.as_str() {
                "project_manager" => Work::Project(instance.project_id.clone()?),
                "drone" => Work::Task(self.coding.state.borrow().as_ref()?.task_id.clone()?),
                _ => return None,
            };
            Some(Scope { target, work })
        });
        let ui = &self.coding.managed;
        if *ui.scope.borrow() == scope {
            return;
        }
        self.reset_managed();
        ui.scope.replace(scope);
        if ui.scope.borrow().is_some() {
            self.load_work(None)
        }
        self.render_managed();
    }

    pub(super) fn managed_editor(&self) -> Option<bool> {
        let ui = &self.coding.managed;
        let scope = ui.scope.borrow();
        let scope = scope.as_ref()?;
        if ui.pending.borrow().contains_key(scope) {
            return Some(true);
        }
        if ui.client.borrow().is_none() {
            return None;
        }
        let details = ui.details.borrow();
        match details.as_ref()? {
            Details::Project(_) => Some(false),
            Details::Task(task, _) if !terminal(task) => Some(false),
            _ => None,
        }
    }

    pub(super) fn render_managed(&self) {
        let ui = &self.coding.managed;
        let scope = ui.scope.borrow();
        let Some(scope) = scope.as_ref() else {
            return;
        };
        ui.panel.set_visible(true);
        let pending = ui.pending.borrow();
        let action = pending.get(scope);
        let details = ui.details.borrow();
        let ready = ui.client.borrow().is_some() && details.is_some();
        let current_drafts = self.coding.drafts.borrow();
        let draft = current_drafts.get(&scope.target);
        let content = !self.coding.message().trim().is_empty()
            || draft.is_some_and(|draft| !draft.attachments.is_empty());
        let product = matches!(scope.work, Work::Project(_));
        ui.requests.set_visible(product && ready);
        ui.more
            .set_visible(product && ui.view_next.borrow().is_some());
        ui.more.set_sensitive(ui.read.pending.borrow().is_none());
        ui.refresh.set_visible(true);
        ui.refresh.set_sensitive(ui.read.pending.borrow().is_none());
        ui.comment.set_label(if product {
            "Request project work"
        } else {
            "Comment on Task"
        });
        let (editable, questions, can_stop, can_resume) = match details.as_ref() {
            Some(Details::Project(_)) => (true, false, false, false),
            Some(Details::Task(task, questions)) if !terminal(task) => (
                true,
                !questions.is_empty(),
                task.stop.is_none(),
                task.stop.is_some() || task.pause.is_some(),
            ),
            _ => (false, false, false, false),
        };
        let writable = editable && action.is_none() && !draft.is_some_and(|draft| draft.uploading);
        ui.comment.set_visible(editable);
        ui.comment.set_sensitive(writable && content);
        ui.questions.set_visible(questions);
        let selected_question = match details.as_ref() {
            Some(Details::Task(_, entries)) if questions => entries
                .iter()
                .find(|entry| ui.question_selected.borrow().as_ref() == Some(&entry.id))
                .map(|entry| entry.payload.comment.as_str()),
            _ => None,
        };
        set_status(&ui.question_text, selected_question.unwrap_or(""), false);
        ui.answer.set_visible(questions);
        ui.answer
            .set_sensitive(writable && content && ui.question_selected.borrow().is_some());
        ui.stop.set_visible(can_stop);
        ui.stop.set_sensitive(writable);
        ui.resume.set_visible(can_resume);
        ui.resume.set_sensitive(writable);
        ui.recover.set_visible(action.is_some());
        ui.recover
            .set_sensitive(action.is_some_and(|action| !action.sending));
        let notice = ui.notice.borrow();
        let notice = notice.get(scope);
        let observed = ui.observed.borrow();
        let (message, error) = if action.is_some_and(|action| action.sending) {
            ("Submitting to Formation…", false)
        } else if let Some(error) = observed.as_deref() {
            (error, true)
        } else if let Some((message, error)) = notice {
            (message.as_str(), *error)
        } else {
            ("", false)
        };
        set_status(&ui.status, message, error);
    }

    fn load_work(self: &Rc<Self>, cursor: Option<String>) {
        let ui = &self.coding.managed;
        let Some(scope) = ui.scope.borrow().clone() else {
            return;
        };
        let work = scope.work.clone();
        let client = ui.client.borrow().clone();
        let config_path = self.connection.path.clone();
        let profile_name = self.connection.profile.clone();
        let page_cursor = cursor;
        self.start(|app| &app.coding.managed.read, async move {
            let client = match client {
                Some(client) => client,
                None => {
                    let service = Service::Formation;
                    let settings = profile::load(&config_path, &profile_name, service)?;
                    let endpoint = profile::resolve_endpoint(None, std::env::var(service.environment_key()).ok().as_deref(), settings.url.as_deref()).context("Add the Formation API endpoint to your Wingman profile to work on Projects and Tasks")?;
                    let client = ServiceClient::new(&endpoint, service, settings.ca_file.as_deref())?;
                    client.connect().await?;
                    client
                }
            };
            let details = match work {
                Work::Project(project) => {
                    let path = {
                        let mut query = url::form_urlencoded::Serializer::new(String::new());
                        query.append_pair("limit", "30");
                        if let Some(cursor) = page_cursor { query.append_pair("cursor", &cursor); }
                        format!("projects/{project}/requests?{}", query.finish())
                    };
                    let page: Page<ProjectRequest> = client.get(&path).await?;
                    if page.items.iter().any(|receipt| receipt.project_id != project) {
                        anyhow::bail!("Formation returned another Project's requests");
                    }
                    Details::Project(page)
                }
                Work::Task(task) => {
                    let task_path = format!("tasks/{task}");
                    let questions_path = format!("{task_path}/questions");
                    let (task, questions) = tokio::try_join!(client.get::<Task>(&task_path), directory::<Question>(&client, &questions_path))?;
                    Details::Task(task, questions)
                }
            };
            Ok((client, details))
        }, move |app, result| {
            let ui = &app.coding.managed;
            if ui.scope.borrow().as_ref() != Some(&scope) { return; }
            match result {
                Ok((client, details)) => {
                    ui.observed.take();
                    ui.client.replace(Some(client));
                    ui.view_next.replace(match &details { Details::Project(page) => page.next_cursor.clone(), _ => None });
                    let question = app.question_id();
                    if ui.active_receipt.borrow().is_none()
                        && let Details::Project(page) = &details
                        && let Some(active) = page.items.iter().find(|receipt| request_active(receipt))
                    {
                        ui.active_receipt.replace(Some(active.clone()));
                    }
                    ui.details.replace(Some(details));
                    app.set_questions(question.as_deref());
                }
                Err(error) => {
                    ui.observed.replace(Some(format!("Formation unavailable · {error:#}")));
                    ui.client.take();
                }
            }
            app.show_work();
            app.render_managed();
            app.render_composer();
        });
        self.show_work();
        self.render_managed();
    }

    fn refresh_project_receipt(self: &Rc<Self>, id: String) {
        let ui = &self.coding.managed;
        let (Some(scope), Some(client)) = (ui.scope.borrow().clone(), ui.client.borrow().clone())
        else {
            return;
        };
        let Work::Project(project) = &scope.work else {
            return;
        };
        let path = format!("projects/{project}/requests/{id}");
        self.start(
            |app| &app.coding.managed.read,
            async move { client.get::<ProjectRequest>(&path).await },
            move |app, result| {
                let ui = &app.coding.managed;
                if ui.scope.borrow().as_ref() != Some(&scope) {
                    return;
                }
                match result {
                    Ok(receipt) => {
                        ui.active_receipt.replace(Some(receipt));
                        ui.observed.take();
                    }
                    Err(error) => {
                        ui.observed
                            .replace(Some(format!("Refreshing Project request · {error:#}")));
                    }
                }
                app.show_work();
                app.render_managed();
            },
        );
    }

    fn show_work(&self) {
        let ui = &self.coding.managed;
        let scope = ui.scope.borrow();
        let Some(scope) = scope.as_ref() else {
            return;
        };
        clear(&ui.heading);
        let meta = self.meta.borrow();
        let details = ui.details.borrow();
        match (&scope.work, details.as_ref()) {
            (Work::Project(project), _) => ui.heading.append(&reference_row(
                "Project",
                project,
                web_link(meta.as_ref(), "formation", &["projects", project], &[]),
            )),
            (Work::Task(id), Some(Details::Task(task, _))) => {
                let active = task
                    .active_role
                    .as_ref()
                    .map(|role| {
                        let actor = task
                            .roles
                            .get(role)
                            .and_then(Option::as_ref)
                            .map(|assignment| {
                                assignment
                                    .agent
                                    .label
                                    .as_deref()
                                    .unwrap_or(&assignment.agent.id)
                            })
                            .unwrap_or("unassigned");
                        format!(" · Active {role} {actor}")
                    })
                    .unwrap_or_default();
                ui.heading.append(&reference_row(
                    &task.effective_payload.title,
                    id,
                    web_link(meta.as_ref(), "formation", &["tasks", id], &[]),
                ));
                ui.heading.append(&text(&format!(
                    "{}{}",
                    task.status.replace('_', " "),
                    active
                )));
            }
            (Work::Task(id), _) => ui.heading.append(&reference_row(
                "Assigned Task",
                id,
                web_link(meta.as_ref(), "formation", &["tasks", id], &[]),
            )),
        }
        if matches!(scope.work, Work::Project(_)) {
            clear(&ui.project_requests);
            let active = ui.active_receipt.borrow();
            if let Some(active) = active.as_ref() {
                ui.project_requests
                    .append(&project_receipt(active, meta.as_ref()));
            }
            if let Some(Details::Project(page)) = details.as_ref() {
                for item in &page.items {
                    if active
                        .as_ref()
                        .is_none_or(|active| active.request_id != item.request_id)
                    {
                        ui.project_requests
                            .append(&project_receipt(item, meta.as_ref()));
                    }
                }
            }
            if ui.project_requests.first_child().is_none() {
                ui.project_requests
                    .append(&text("No requests have been recorded."));
            }
        }
    }

    fn set_questions(self: &Rc<Self>, selected: Option<&str>) {
        let ui = &self.coding.managed;
        let details = ui.details.borrow();
        let Some(Details::Task(_, questions)) = details.as_ref() else {
            return;
        };
        let choices: Vec<_> = questions
            .iter()
            .map(|question| {
                let title: String = question.payload.comment.chars().take(54).collect();
                format!("{title} · {}", question.id)
            })
            .collect();
        if *ui.question_choices.borrow() == choices {
            return;
        }
        let popover = gtk::Popover::new();
        let rows = column(5);
        let scroll = gtk::ScrolledWindow::builder()
            .hscrollbar_policy(gtk::PolicyType::Never)
            .propagate_natural_height(true)
            .min_content_width(300)
            .max_content_height(240)
            .child(&rows)
            .build();
        let mut current = None;
        for (question, label) in questions.iter().zip(&choices) {
            let button = gtk::Button::builder().child(&text(label)).build();
            let id = question.id.clone();
            if selected == Some(&id) {
                current = Some(id.clone());
            }
            let menu = popover.downgrade();
            self.on_click(&button, move |app| {
                let ui = &app.coding.managed;
                ui.question_selected.replace(Some(id.clone()));
                ui.questions.set_label("Change Task question");
                if let Some(menu) = menu.upgrade() {
                    menu.popdown();
                }
                app.render_managed();
            });
            rows.append(&button);
        }
        ui.questions.set_label(if current.is_some() {
            "Change Task question"
        } else {
            "Choose Task question"
        });
        ui.question_selected.replace(current);
        ui.question_choices.replace(choices);
        popover.set_child(Some(&scroll));
        ui.questions.set_popover(Some(&popover));
    }

    fn question_id(&self) -> Option<String> {
        self.coding.managed.question_selected.borrow().clone()
    }

    fn post_content(self: &Rc<Self>, answer_question: bool) {
        let ui = &self.coding.managed;
        let Some(scope) = ui.scope.borrow().clone() else {
            return;
        };
        self.save_draft();
        let drafts = self.coding.drafts.borrow();
        let Some(draft) = drafts.get(&scope.target) else {
            return;
        };
        let comment = draft.text.clone();
        let attachments = draft.attachments.clone();
        drop(drafts);
        let operation = match &scope.work {
            Work::Project(_) => Operation::Project {
                comment,
                attachments,
            },
            Work::Task(_) => {
                let question = self.question_id();
                if answer_question && question.is_none() {
                    return;
                }
                Operation::Note {
                    comment,
                    attachments,
                    question: if answer_question { question } else { None },
                }
            }
        };
        self.submit_work(Some((scope, operation)));
    }

    fn change_prompt(self: &Rc<Self>, resume: bool) {
        let ui = &self.coding.managed;
        let Some(scope) = ui.scope.borrow().clone() else {
            return;
        };
        let details = ui.details.borrow();
        let Some(Details::Task(task, _)) = details.as_ref() else {
            return;
        };
        let interruption = if resume {
            let Some(entry) = task.stop.as_ref().or(task.pause.as_ref()) else {
                return;
            };
            Some(entry.entry_id.clone())
        } else {
            None
        };
        drop(details);
        let title = if resume { "Resume Task" } else { "Stop Task" };
        let dialog = gtk::Window::builder()
            .title(title)
            .transient_for(&self.window)
            .modal(true)
            .default_width(450)
            .build();
        dialog.add_css_class("coding");
        let panel = column(9);
        let reason = gtk::Entry::new();
        panel.append(&field_label("Reason", &reason));
        panel.append(&reason);
        let submit = gtk::Button::with_label(title);
        let cancel = gtk::Button::with_label("Cancel");
        panel.append(&buttons(&[&cancel, &submit]));
        dialog.set_child(Some(&panel));
        let close = dialog.downgrade();
        cancel.connect_clicked(move |_| {
            if let Some(dialog) = close.upgrade() {
                dialog.close();
            }
        });
        let close = dialog.downgrade();
        self.on_click(&submit, move |app| {
            let explanation = reason.text().trim().to_owned();
            if explanation.is_empty() {
                reason.grab_focus();
                return;
            }
            app.submit_work(Some((
                scope.clone(),
                Operation::Change {
                    reason: explanation,
                    interruption: interruption.clone(),
                },
            )));
            if let Some(dialog) = close.upgrade() {
                dialog.close();
            }
        });
        dialog.present();
    }

    fn submit_work(self: &Rc<Self>, intent: Option<(Scope, Operation)>) {
        let ui = &self.coding.managed;
        let Some(scope) = ui.scope.borrow().clone() else {
            return;
        };
        let mut pending = ui.pending.borrow_mut();
        if let Some((target, operation)) = intent {
            if target != scope || pending.contains_key(&scope) {
                return;
            }
            let Some(client) = ui.client.borrow().clone() else {
                return;
            };
            pending.insert(
                scope.clone(),
                Pending {
                    key: Uuid::new_v4(),
                    client,
                    operation,
                    sending: false,
                },
            );
        }
        let Some(command) = pending.get_mut(&scope) else {
            return;
        };
        if command.sending {
            return;
        }
        command.sending = true;
        let key = command.key;
        let client = command.client.clone();
        let operation = command.operation.clone();
        drop(pending);
        ui.notice.borrow_mut().remove(&scope);
        self.render_managed();
        self.render_composer();
        let work = scope.work.clone();
        let worker_operation = operation.clone();
        let job = self.runtime.spawn(async move {
            match (work, worker_operation) {
                (
                    Work::Project(project),
                    Operation::Project {
                        comment,
                        attachments,
                    },
                ) => {
                    let receipt =
                        request_project(&client, &project, key, &comment, &attachments).await?;
                    if receipt.project_id != project {
                        anyhow::bail!("Formation returned a receipt for another Project");
                    }
                    Ok((
                        format!("Project request · {}", receipt.state),
                        Some(receipt),
                    ))
                }
                (
                    Work::Task(task),
                    Operation::Note {
                        comment,
                        attachments,
                        question,
                    },
                ) => {
                    let receipt = annotate(
                        &client,
                        &task,
                        key,
                        &comment,
                        &attachments,
                        question.as_deref(),
                    )
                    .await?;
                    if receipt.task_id != task {
                        anyhow::bail!("Formation returned a different Task");
                    }
                    Ok((
                        format!("Task entry {} · {}", receipt.entry_id, receipt.status),
                        None,
                    ))
                }
                (
                    Work::Task(task),
                    Operation::Change {
                        reason,
                        interruption,
                    },
                ) => {
                    let receipt =
                        change_task(&client, &task, key, &reason, interruption.as_deref()).await?;
                    if receipt.task_id != task {
                        anyhow::bail!("Formation returned a different Task");
                    }
                    Ok((format!("Task command recorded · {}", receipt.status), None))
                }
                _ => anyhow::bail!("Command target changed"),
            }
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
            app.finish_work(scope, operation, result);
        });
    }

    fn finish_work(
        self: &Rc<Self>,
        scope: Scope,
        operation: Operation,
        result: Result<(String, Option<ProjectRequest>)>,
    ) {
        let ui = &self.coding.managed;
        let current = ui.scope.borrow().as_ref() == Some(&scope);
        let mut pending = ui.pending.borrow_mut();
        let mut clear_input = false;
        let notice = match result {
            Ok((notice, receipt)) => {
                pending.remove(&scope);
                if current && let Some(receipt) = receipt {
                    ui.requests.set_expanded(true);
                    ui.active_receipt.replace(Some(receipt));
                }
                if matches!(
                    operation,
                    Operation::Project { .. } | Operation::Note { .. }
                ) && let Some(draft) = self.coding.drafts.borrow_mut().get_mut(&scope.target)
                {
                    draft.text.clear();
                    draft.attachments.clear();
                    clear_input = current;
                }
                (notice, false)
            }
            Err(error) => {
                if error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|e| (400..500).contains(&e.status))
                {
                    pending.remove(&scope);
                } else if let Some(command) = pending.get_mut(&scope) {
                    command.sending = false;
                }
                (format!("{error:#}"), true)
            }
        };
        let accepted = !notice.1;
        drop(pending);
        ui.notice.borrow_mut().insert(scope, notice);
        if current {
            if clear_input {
                self.coding.input.buffer().set_text("");
            }
            self.render_managed();
            self.render_composer();
            self.show_work();
            if accepted {
                self.load_work(None);
            }
        }
    }
}

fn request_active(receipt: &ProjectRequest) -> bool {
    matches!(receipt.state.as_str(), "queued" | "pending" | "running")
}

fn terminal(task: &Task) -> bool {
    matches!(
        task.status.as_str(),
        "done" | "failed" | "blocked" | "cancelled"
    )
}

fn project_receipt(receipt: &ProjectRequest, meta: Option<&Meta>) -> gtk::Box {
    let row = gtk::Box::new(gtk::Orientation::Vertical, 3);
    let error = receipt
        .error_code
        .as_ref()
        .map(|code| format!(" · {code}"))
        .unwrap_or_default();
    let label = text(&format!(
        "Request {} · {}{error}",
        receipt.request_id, receipt.state
    ));
    label.set_selectable(true);
    row.append(&label);
    row.append(&reference_row(
        "Project Manager",
        &receipt.manager_id,
        web_link(meta, "hangar", &["instances", &receipt.manager_id], &[]),
    ));
    for task in &receipt.task_ids {
        row.append(&reference_row(
            "Task",
            task,
            web_link(meta, "formation", &["tasks", task], &[]),
        ));
    }
    row
}
