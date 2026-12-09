use super::*;
use uuid::Uuid;
use wingman_client::{
    api::ApiFailure,
    coding::{Group, Harness, InstanceDraft, Node, Template, directory},
};

struct Catalog {
    group_id: String,
    nodes: Vec<Node>,
    templates: Vec<Template>,
    harnesses: Vec<Harness>,
}

impl Catalog {
    async fn load(client: &ServiceClient) -> Result<Self> {
        let (nodes, groups, templates, harnesses) = tokio::try_join!(
            directory::<Node>(client, "nodes"),
            directory::<Group>(client, "groups"),
            directory::<Template>(client, "templates"),
            directory::<Harness>(client, "harnesses")
        )?;
        let group = groups
            .into_iter()
            .find(|group| {
                group.base_group == "direct"
                    && group.origin == "built_in"
                    && group.retired_at.is_none()
            })
            .context("Hangar did not publish a Direct Coding group")?;
        Ok(Self {
            group_id: group.id,
            nodes: nodes
                .into_iter()
                .filter(|node| node.retired_at.is_none() && node.reachability == "reachable")
                .collect(),
            templates: templates
                .into_iter()
                .filter(|template| {
                    template.retired_at.is_none()
                        && group.compatible_template_ids.contains(&template.id)
                })
                .collect(),
            harnesses: harnesses
                .into_iter()
                .filter(|harness| harness.retired_at.is_none())
                .collect(),
        })
    }
}

struct Form {
    dialog: gtk::Window,
    create: gtk::Button,
    cancel: gtk::Button,
    fields: gtk::Box,
    status: gtk::Label,
    label: gtk::Entry,
    workspace: gtk::Entry,
    node: gtk::DropDown,
    template: gtk::DropDown,
    harness: gtk::DropDown,
    compatible_harnesses: RefCell<Vec<usize>>,
    catalog: Catalog,
    owner: ServiceClient,
    deployment: String,
    pending: RefCell<Option<(Uuid, InstanceDraft)>>,
    sending: Cell<bool>,
}

impl Desktop {
    pub(super) fn create_instance(self: &Rc<Self>) {
        let (Some(client), Some(meta)) = (self.client.borrow().clone(), self.meta.borrow().clone())
        else {
            return;
        };
        self.new_instance.set_sensitive(false);
        let owner = client.clone();
        let job = self
            .runtime
            .spawn(async move { Catalog::load(&client).await });
        let app = Rc::downgrade(self);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            let Some(app) = app.upgrade() else { return };
            if !app.on_deployment(&owner, &meta.deployment.id) {
                return;
            }
            app.new_instance.set_sensitive(true);
            match result {
                Ok(catalog) => Form::present(&app, catalog, owner, meta.deployment.id),
                Err(error) => set_status(
                    &app.fleet_status,
                    &format!("Loading instance options · {error:#}"),
                    true,
                ),
            }
        });
    }

    fn on_deployment(&self, client: &ServiceClient, deployment: &str) -> bool {
        self.client
            .borrow()
            .as_ref()
            .is_some_and(|current| current.base == client.base)
            && self
                .meta
                .borrow()
                .as_ref()
                .is_some_and(|meta| meta.deployment.id == deployment)
    }
}

impl Form {
    fn present(app: &Rc<Desktop>, catalog: Catalog, owner: ServiceClient, deployment: String) {
        let dialog = gtk::Window::builder()
            .title("New direct instance")
            .transient_for(&app.window)
            .modal(true)
            .default_width(495)
            .build();
        dialog.add_css_class("coding");
        let cancel = gtk::Button::with_label("Cancel");
        let create = gtk::Button::with_label("Create");
        create.add_css_class("suggested-action");
        dialog.set_default_widget(Some(&create));

        let body = column(8);
        let fields = column(6);
        let label = gtk::Entry::new();
        let workspace = gtk::Entry::builder()
            .placeholder_text("/path/on/the/selected/node")
            .build();
        fields.append(&field_label("Label", &label));
        fields.append(&label);
        fields.append(&field_label("Workspace on node", &workspace));
        fields.append(&workspace);
        let node = dropdown(
            &fields,
            "Node",
            catalog
                .nodes
                .iter()
                .map(|node| format!("{}@{}", node.ssh.user, node.ssh.host)),
        );
        let template = dropdown(
            &fields,
            "Template",
            catalog
                .templates
                .iter()
                .map(|template| template.name.clone()),
        );
        let harness = dropdown(&fields, "Harness", std::iter::empty());
        let status = text("");
        body.append(&fields);
        body.append(&status);
        body.append(&buttons(&[&cancel, &create]));
        dialog.set_child(Some(&body));

        let form = Rc::new(Self {
            dialog,
            create,
            cancel,
            fields,
            status,
            label,
            workspace,
            node,
            template,
            harness,
            catalog,
            owner,
            deployment,
            compatible_harnesses: RefCell::default(),
            pending: RefCell::default(),
            sending: Cell::new(false),
        });
        form.update_harnesses();
        let weak = Rc::downgrade(&form);
        form.template.connect_selected_notify(move |_| {
            if let Some(form) = weak.upgrade() {
                form.update_harnesses()
            }
        });
        let window = form.dialog.downgrade();
        form.cancel.connect_clicked(move |_| {
            if let Some(window) = window.upgrade() {
                window.close()
            }
        });
        let weak_app = Rc::downgrade(app);
        let form_state = form.clone();
        let handler = form.create.connect_clicked(move |_| {
            if let Some(app) = weak_app.upgrade() {
                form_state.submit(&app)
            }
        });
        let handler = RefCell::new(Some(handler));
        let button = form.create.downgrade();
        let form_state = Rc::downgrade(&form);
        form.dialog.connect_close_request(move |_| {
            if form_state.upgrade().is_some_and(|form| form.sending.get()) {
                return gtk::glib::Propagation::Stop;
            }
            if let (Some(button), Some(handler)) = (button.upgrade(), handler.take()) {
                button.disconnect(handler);
            }
            gtk::glib::Propagation::Proceed
        });
        let keys = gtk::EventControllerKey::new();
        let window = form.dialog.downgrade();
        keys.connect_key_pressed(move |_, key, _, _| {
            if key == gtk::gdk::Key::Escape
                && let Some(window) = window.upgrade()
            {
                window.close();
                return gtk::glib::Propagation::Stop;
            }
            gtk::glib::Propagation::Proceed
        });
        form.dialog.add_controller(keys);
        form.dialog.present();
    }

    fn update_harnesses(&self) {
        let Some(template) = self
            .catalog
            .templates
            .get(self.template.selected() as usize)
        else {
            self.create.set_sensitive(false);
            set_status(&self.status, "No compatible templates are available.", true);
            return;
        };
        let mut compatible = self.compatible_harnesses.borrow_mut();
        *compatible = self
            .catalog
            .harnesses
            .iter()
            .enumerate()
            .filter(|(_, harness)| harness.compatible_template_ids.contains(&template.id))
            .map(|(index, _)| index)
            .collect();
        let names: Vec<_> = compatible
            .iter()
            .map(|index| {
                let harness = &self.catalog.harnesses[*index];
                format!("{} · {}", harness.name, harness.connector)
            })
            .collect();
        let options: Vec<_> = names.iter().map(String::as_str).collect();
        self.harness
            .set_model(Some(&gtk::StringList::new(&options)));
        let message = if self.catalog.nodes.is_empty() {
            "No reachable nodes are available."
        } else if names.is_empty() {
            "No harnesses support this template."
        } else {
            ""
        };
        set_status(&self.status, message, !message.is_empty());
        self.create.set_sensitive(message.is_empty());
    }

    fn draft(&self) -> Option<InstanceDraft> {
        let node = self.catalog.nodes.get(self.node.selected() as usize)?;
        let template = self
            .catalog
            .templates
            .get(self.template.selected() as usize)?;
        let index = *self
            .compatible_harnesses
            .borrow()
            .get(self.harness.selected() as usize)?;
        let harness = &self.catalog.harnesses[index];
        let label = self.label.text().trim().to_owned();
        let workspace = self.workspace.text().trim().to_owned();
        if label.is_empty() || workspace.is_empty() {
            return None;
        }
        Some(InstanceDraft {
            node_id: node.id.clone(),
            label,
            group_id: self.catalog.group_id.clone(),
            template_id: template.id.clone(),
            harness_id: harness.id.clone(),
            workspace,
        })
    }

    fn submit(self: &Rc<Self>, app: &Rc<Desktop>) {
        if self.sending.get() || !app.on_deployment(&self.owner, &self.deployment) {
            return;
        }
        let mut pending = self.pending.borrow_mut();
        if pending.is_none() {
            let Some(draft) = self.draft() else {
                set_status(
                    &self.status,
                    "Select an instance configuration and enter a label and workspace.",
                    true,
                );
                return;
            };
            *pending = Some((Uuid::new_v4(), draft));
        }
        let (key, draft) = pending.as_ref().expect("saved instance request").clone();
        drop(pending);
        self.sending.set(true);
        self.fields.set_sensitive(false);
        self.create.set_sensitive(false);
        self.cancel.set_sensitive(false);
        self.dialog.set_deletable(false);
        set_status(&self.status, "Creating instance…", false);
        let client = self.owner.clone();
        let job = app
            .runtime
            .spawn(async move { draft.create::<Instance>(&client, key).await });
        let form = self.clone();
        let app = Rc::downgrade(app);
        gtk::glib::spawn_future_local(async move {
            let result = job
                .await
                .map_err(anyhow::Error::from)
                .and_then(|result| result);
            form.sending.set(false);
            form.create.set_sensitive(true);
            form.cancel.set_sensitive(true);
            form.dialog.set_deletable(true);
            match result {
                Ok(instance) => {
                    form.dialog.close();
                    if let Some(app) = app
                        .upgrade()
                        .filter(|app| app.on_deployment(&form.owner, &form.deployment))
                    {
                        app.filter.set_selected(0);
                        app.open_instance(instance);
                        app.refresh_fleet();
                    }
                }
                Err(error) => {
                    let rejected = error
                        .downcast_ref::<ApiFailure>()
                        .is_some_and(|e| (400..500).contains(&e.status));
                    if rejected {
                        form.pending.take();
                    }
                    form.fields.set_sensitive(rejected);
                    form.create.set_label(if rejected {
                        "Create"
                    } else {
                        "Recover creation"
                    });
                    set_status(&form.status, &format!("{error:#}"), true);
                }
            }
        });
    }
}

fn dropdown(fields: &gtk::Box, label: &str, names: impl Iterator<Item = String>) -> gtk::DropDown {
    let names: Vec<_> = names.collect();
    let names: Vec<_> = names.iter().map(String::as_str).collect();
    let dropdown = gtk::DropDown::from_strings(&names);
    fields.append(&text(label));
    dropdown.update_property(&[gtk::accessible::Property::Label(label)]);
    fields.append(&dropdown);
    dropdown
}
