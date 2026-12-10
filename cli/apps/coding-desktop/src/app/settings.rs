use super::creation::dropdown;
use super::*;
use wingman_client::{
    api::ApiFailure,
    coding::{
        ModelChoice, Selection, SettingsCommand, model_choices, model_name, tool_name, tools,
    },
};

pub(super) struct ModelFields {
    model: gtk::DropDown,
    effort: gtk::DropDown,
    filter: gtk::SearchEntry,
    choices: RefCell<Vec<ModelChoice>>,
    offered: RefCell<Vec<ModelChoice>>,
    changing: Cell<bool>,
}

impl ModelFields {
    pub(super) fn new(fields: &gtk::Box) -> Rc<Self> {
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 10);
        let model_column = gtk::Box::new(gtk::Orientation::Vertical, 4);
        model_column.set_hexpand(true);
        let effort_column = gtk::Box::new(gtk::Orientation::Vertical, 4);
        let filter = gtk::SearchEntry::builder()
            .placeholder_text("Find a model")
            .build();
        filter.update_property(&[gtk::accessible::Property::Label("Find a model")]);
        fields.append(&filter);
        let model = dropdown(&model_column, "Model", std::iter::empty());
        let effort = dropdown(&effort_column, "Reasoning", std::iter::empty());
        row.append(&model_column);
        row.append(&effort_column);
        fields.append(&row);

        let fields = Rc::new(Self {
            model,
            effort,
            filter,
            choices: RefCell::default(),
            offered: RefCell::default(),
            changing: Cell::new(false),
        });
        let weak = Rc::downgrade(&fields);
        fields.model.connect_selected_notify(move |_| {
            if let Some(fields) = weak.upgrade()
                && !fields.changing.get()
            {
                let preferred = fields
                    .effort
                    .selected_item()
                    .and_downcast::<gtk::StringObject>()
                    .map(|value| value.string());
                fields.update_efforts(preferred.as_deref().unwrap_or_default());
            }
        });
        let weak = Rc::downgrade(&fields);
        fields.filter.connect_changed(move |_| {
            if let Some(fields) = weak.upgrade()
                && !fields.changing.get()
            {
                fields.filter_models(fields.selection().as_ref());
            }
        });
        fields
    }

    pub(super) fn set(&self, choices: Vec<ModelChoice>, current: &Selection) {
        self.offered.replace(choices);
        self.changing.set(true);
        self.filter.set_text("");
        self.changing.set(false);
        self.filter_models(Some(current));
    }

    fn filter_models(&self, current: Option<&Selection>) {
        let search = self.filter.text().trim().to_lowercase();
        let choices = self
            .offered
            .borrow()
            .iter()
            .filter(|choice| {
                choice.model.to_lowercase().contains(&search)
                    || model_name(&choice.model).to_lowercase().contains(&search)
            })
            .cloned()
            .collect::<Vec<_>>();
        let names = choices
            .iter()
            .map(|choice| model_name(&choice.model))
            .collect::<Vec<_>>();
        let options = gtk::StringList::new(&names.iter().map(String::as_str).collect::<Vec<_>>());
        let index = choices
            .iter()
            .position(|choice| current.is_some_and(|current| choice.model == current.model))
            .unwrap_or(0);
        self.changing.set(true);
        self.choices.replace(choices);
        self.model.set_model(Some(&options));
        self.model.set_selected(index as u32);
        self.update_efforts(current.map_or("", |current| current.effort.as_str()));
        self.changing.set(false);
    }

    fn update_efforts(&self, preferred: &str) {
        let choices = self.choices.borrow();
        let Some(model) = choices.get(self.model.selected() as usize) else {
            self.effort.set_model(Some(&gtk::StringList::new(&[])));
            return;
        };
        let efforts = model.efforts.iter().map(String::as_str).collect::<Vec<_>>();
        self.effort.set_model(Some(&gtk::StringList::new(&efforts)));
        self.effort
            .set_selected(model.effort_index(preferred) as u32);
    }

    pub(super) fn selection(&self) -> Option<Selection> {
        let choices = self.choices.borrow();
        let model = choices.get(self.model.selected() as usize)?;
        let effort = model.efforts.get(self.effort.selected() as usize)?;
        Some(Selection {
            model: model.model.clone(),
            effort: effort.clone(),
        })
    }

    pub(super) fn no_matches(&self) -> bool {
        !self.filter.text().is_empty() && self.choices.borrow().is_empty()
    }
}

impl Desktop {
    pub(super) fn open_model_settings(self: &Rc<Self>) {
        let (Some(client), Some(instance), Some(deployment)) = (
            self.client.borrow().clone(),
            self.selected.borrow().clone(),
            self.meta
                .borrow()
                .as_ref()
                .map(|meta| meta.deployment.id.clone()),
        ) else {
            return;
        };

        let dialog = gtk::Window::builder()
            .title(format!("{} model settings", tool_name(&instance.connector)))
            .default_width(470)
            .transient_for(&self.window)
            .modal(true)
            .build();
        dialog.add_css_class("coding");
        let body = column(10);
        let status = text("Loading model settings…");
        body.append(&status);
        let fields = column(6);
        let picker = ModelFields::new(&fields);
        fields.set_visible(false);
        body.append(&fields);
        let cancel = gtk::Button::with_label("Close");
        let save = gtk::Button::with_label("Save settings");
        save.add_css_class("suggested-action");
        save.set_sensitive(false);
        body.append(&buttons(&[&cancel, &save]));
        dialog.set_child(Some(&body));

        let window = dialog.downgrade();
        cancel.connect_clicked(move |_| {
            if let Some(window) = window.upgrade() {
                window.close();
            }
        });
        let busy = Rc::new(Cell::new(false));
        dialog.connect_close_request({
            let busy = busy.clone();
            move |_| {
                if busy.get() {
                    gtk::glib::Propagation::Stop
                } else {
                    gtk::glib::Propagation::Proceed
                }
            }
        });
        dialog.present();

        let reader = client.clone();
        let id = instance.id;
        let job = self.runtime.spawn(async move {
            let version = reader.read::<Instance>(&format!("instances/{id}")).await?;
            anyhow::ensure!(version.data.id == id, "Hangar returned a different thread");
            let etag = version
                .etag
                .context("Hangar did not return the instance version")?;
            let tools = tools(&reader, &version.data.node.id).await?;
            let current = Selection {
                model: version.data.model,
                effort: version.data.effort,
            };
            let choices = model_choices(&tools, &version.data.connector, &current);
            Ok::<_, anyhow::Error>((id, etag, current, choices))
        });
        let window = dialog.downgrade();
        let weak = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|value| value);
            if window.upgrade().is_none() {
                return;
            }
            let (id, etag, initial, choices) = match result {
                Ok(value) => value,
                Err(error) => {
                    set_status(&status, &format!("{error:#}"), true);
                    return;
                }
            };
            set_status(&status, "", false);
            picker.set(choices, &initial);
            fields.set_visible(true);
            save.set_sensitive(true);
            let pending = Rc::new(RefCell::new(None::<SettingsCommand>));
            save.connect_clicked(move |save| {
                let Some(app) = weak.upgrade() else { return };
                let Some(selection) = picker.selection().filter(|selected| *selected != initial)
                else {
                    return;
                };
                if busy.replace(true) {
                    return;
                }
                let command = pending
                    .borrow_mut()
                    .get_or_insert_with(|| {
                        SettingsCommand::new(id.clone(), etag.clone(), selection)
                    })
                    .clone();
                let client = client.clone();
                let job = app
                    .runtime
                    .spawn(async move { command.send::<Instance>(&client).await });
                save.set_sensitive(false);
                fields.set_sensitive(false);
                cancel.set_sensitive(false);
                set_status(&status, "Saving…", false);
                let (status, save, fields, cancel, busy, window, pending, weak, deployment) = (
                    status.clone(),
                    save.clone(),
                    fields.clone(),
                    cancel.clone(),
                    busy.clone(),
                    window.clone(),
                    pending.clone(),
                    weak.clone(),
                    deployment.clone(),
                );
                gtk::glib::spawn_future_local(async move {
                    let result = job
                        .await
                        .map_err(anyhow::Error::from)
                        .and_then(|value| value);
                    busy.set(false);
                    cancel.set_sensitive(true);
                    match result {
                        Ok(updated) => {
                            if let Some(window) = window.upgrade() {
                                window.close();
                            }
                            if let Some(app) = weak.upgrade() {
                                app.apply_instance_settings(updated, &deployment);
                                app.focus_editor();
                            }
                        }
                        Err(error) => {
                            let rejected =
                                error.downcast_ref::<ApiFailure>().is_some_and(|failure| {
                                    (400..500).contains(&failure.status)
                                        && failure.status != 408
                                        && !failure.retryable
                                });
                            let stale = error
                                .downcast_ref::<ApiFailure>()
                                .is_some_and(|failure| failure.status == 412);
                            if rejected {
                                pending.take();
                            }
                            save.set_label(if rejected {
                                "Save settings"
                            } else {
                                "Retry settings"
                            });
                            fields.set_sensitive(rejected && !stale);
                            save.set_sensitive(!stale);
                            set_status(&status, &format!("{error:#}"), true);
                        }
                    }
                });
            });
        });
    }
}
