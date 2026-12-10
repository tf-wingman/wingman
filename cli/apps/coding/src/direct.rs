use crate::{App, Direction, FormMode, Reply, Scope, WriteReply};
use anyhow::{Result, ensure};
use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use tokio::time::Instant;
use uuid::Uuid;
use wingman_client::{
    api::{ApiFailure, ServiceClient},
    coding::{
        Attachment, DirectCatalog, Harness, InstanceDraft, ModelChoice, PendingInput, Selection,
        SettingsCommand, TurnReceipt, model_choices, tool_name, tools,
    },
};
use wingman_terminal::{form::Form, text::TextInput, textarea::TextArea};

pub struct Draft {
    pub text: TextArea,
    pub attachments: Vec<Attachment>,
    pub pending: Option<PendingInput>,
}

impl Default for Draft {
    fn default() -> Self {
        Self {
            text: TextArea::new(String::new()),
            attachments: vec![],
            pending: None,
        }
    }
}

pub fn rejection(error: &anyhow::Error) -> bool {
    error
        .downcast_ref::<ApiFailure>()
        .is_some_and(|e| (400..500).contains(&e.status) && e.status != 408 && !e.retryable)
}

pub async fn transmit(
    client: &ServiceClient,
    instance: &str,
    pending: &PendingInput,
    retry: bool,
) -> Result<TurnReceipt> {
    let receipt = if retry {
        match pending.receipt(client, instance).await {
            Err(error)
                if error
                    .downcast_ref::<ApiFailure>()
                    .is_some_and(|error| error.status == 404 && error.code == "unknown_turn") =>
            {
                pending.send(client, instance).await?
            }
            existing => existing?,
        }
    } else {
        pending.send(client, instance).await?
    };
    ensure!(
        receipt.instance_id == instance && receipt.request_id == pending.request_id.to_string(),
        "Hangar returned another turn receipt"
    );
    Ok(receipt)
}

#[derive(Default)]
pub struct ModelPicker {
    options: Vec<ModelChoice>,
    model: usize,
    effort: usize,
    search: String,
}

impl ModelPicker {
    pub fn new(options: Vec<ModelChoice>, defaults: &Selection) -> Self {
        let model = options
            .iter()
            .position(|choice| choice.model == defaults.model)
            .unwrap_or(0);
        let effort = options
            .get(model)
            .map_or(0, |choice| choice.effort_index(&defaults.effort));
        Self {
            options,
            model,
            effort,
            search: String::new(),
        }
    }

    pub fn selection(&self) -> Option<Selection> {
        let option = self.options.get(self.model)?;
        Some(Selection {
            model: option.model.clone(),
            effort: option.efforts[self.effort].clone(),
        })
    }

    fn choose_model(&mut self, index: usize) {
        let preferred = self.selection().map_or(String::new(), |value| value.effort);
        self.model = index;
        self.effort = self.options[index].effort_index(&preferred);
    }

    fn matches(&self) -> Vec<usize> {
        self.options
            .iter()
            .enumerate()
            .filter_map(|(index, option)| {
                (option.model.to_lowercase().contains(&self.search)
                    || wingman_client::coding::model_name(&option.model)
                        .to_lowercase()
                        .contains(&self.search))
                .then_some(index)
            })
            .collect()
    }

    pub fn cycle(&mut self, model: bool, delta: isize) {
        if model {
            let offered = self.matches();
            if offered.is_empty() {
                return;
            }
            let index = offered
                .iter()
                .position(|index| *index == self.model)
                .unwrap_or(0);
            self.choose_model(offered[wrap(index, delta, offered.len())]);
        } else if let Some(active) = self.options.get(self.model) {
            self.effort = wrap(self.effort, delta, active.efforts.len());
        }
    }

    pub fn filter(&mut self, input: Option<char>) {
        if let Some(input) = input {
            self.search.extend(input.to_lowercase());
        } else {
            self.search.pop();
        }
        let offered = self.matches();
        if !offered.contains(&self.model)
            && let Some(index) = offered.first()
        {
            self.choose_model(*index);
        }
    }

    pub fn update(&self, form: &mut Form, offset: usize) {
        let selection = self.selection();
        let model = selection.as_ref().map_or_else(
            || "Profile default".to_owned(),
            |value| wingman_client::coding::model_name(&value.model),
        );
        let model = if self.search.is_empty() {
            model
        } else {
            let matches = self.matches();
            let selected = matches.iter().position(|index| *index == self.model);
            match selected {
                Some(index) => format!(
                    "{model}  [{} · {}/{}]",
                    self.search,
                    index + 1,
                    matches.len()
                ),
                None => format!("{model}  [{} · No matches]", self.search),
            }
        };
        form.fields[offset].1 = TextInput::new(model);
        form.fields[offset + 1].1 = TextInput::new(
            selection.map_or_else(|| "Profile default".into(), |value| value.effort),
        );
    }
}

fn wrap(index: usize, delta: isize, count: usize) -> usize {
    (index as isize + delta).rem_euclid(count as isize) as usize
}

pub fn picker_key(picker: &mut ModelPicker, form: &mut Form, offset: usize, key: KeyEvent) -> bool {
    let model = form.focus == offset;
    match key.code {
        KeyCode::Left | KeyCode::Up => picker.cycle(model, -1),
        KeyCode::Right | KeyCode::Down => picker.cycle(model, 1),
        KeyCode::Char(' ') if !model => picker.cycle(model, 1),
        KeyCode::Char(character)
            if model
                && !key
                    .modifiers
                    .intersects(KeyModifiers::CONTROL | KeyModifiers::ALT) =>
        {
            picker.filter(Some(character))
        }
        KeyCode::Backspace if model => picker.filter(None),
        _ => return false,
    }
    picker.update(form, offset);
    true
}

pub struct SettingsEditor {
    instance: String,
    connector: String,
    etag: String,
    initial: Selection,
    pub picker: ModelPicker,
    pub pending: Option<SettingsCommand>,
}

impl SettingsEditor {
    async fn load(client: &ServiceClient, id: &str) -> Result<Self> {
        let version = client
            .read::<crate::Instance>(&format!("instances/{id}"))
            .await?;
        let instance = version.data;
        ensure!(instance.id == id, "Hangar returned a different thread");
        let etag = version
            .etag
            .ok_or_else(|| anyhow::anyhow!("Hangar did not return the instance version"))?;
        let tools = tools(client, &instance.node.id).await?;
        let initial = Selection {
            model: instance.model,
            effort: instance.effort,
        };
        let picker = ModelPicker::new(
            model_choices(&tools, &instance.connector, &initial),
            &initial,
        );
        Ok(Self {
            instance: instance.id,
            connector: instance.connector,
            etag,
            initial,
            picker,
            pending: None,
        })
    }

    pub fn form(&self) -> Form {
        let mut form = Form::new(
            &format!("{} model settings", tool_name(&self.connector)),
            [
                ("Model · ← / → or type to find".into(), String::new()),
                ("Reasoning · ← / →".into(), String::new()),
            ],
            "Save settings",
        );
        self.picker.update(&mut form, 0);
        form
    }

    pub fn command(&mut self) -> Option<SettingsCommand> {
        if self.pending.is_none() {
            let selection = self
                .picker
                .selection()
                .filter(|value| *value != self.initial)?;
            self.pending = Some(SettingsCommand::new(
                self.instance.clone(),
                self.etag.clone(),
                selection,
            ));
        }
        self.pending.clone()
    }
}

pub struct Creation {
    catalog: DirectCatalog,
    selected: [usize; 3],
    pub model: ModelPicker,
    pub pending: Option<(Uuid, InstanceDraft)>,
}

impl Creation {
    pub async fn load(client: &ServiceClient) -> Result<Self> {
        let catalog = DirectCatalog::load(client).await?;
        ensure!(!catalog.nodes.is_empty(), "Hangar has no reachable nodes");
        ensure!(
            !catalog.templates.is_empty(),
            "No direct template has a compatible coding tool"
        );
        let mut creation = Self {
            catalog,
            selected: [0; 3],
            model: ModelPicker::default(),
            pending: None,
        };
        creation.reset_model();
        Ok(creation)
    }

    fn harnesses(&self) -> impl Iterator<Item = &Harness> {
        let template = &self.catalog.templates[self.selected[1]].id;
        self.catalog
            .harnesses
            .iter()
            .filter(move |h| h.compatible_template_ids.contains(template))
    }

    fn harness(&self) -> &Harness {
        self.harnesses()
            .nth(self.selected[2])
            .expect("compatible coding tool")
    }

    fn reset_model(&mut self) {
        let node = &self.catalog.nodes[self.selected[0]];
        let harness = self.harness();
        self.model = ModelPicker::new(self.catalog.models(node, harness), &harness.defaults());
    }

    pub fn form(&self) -> Form {
        let mut form = Form::new(
            "New coding thread",
            [
                ("Thread name".into(), String::new()),
                ("Workspace on the selected node".into(), String::new()),
                ("Node · ← / →".into(), String::new()),
                ("Template · ← / →".into(), String::new()),
                ("Coding tool · ← / →".into(), String::new()),
                ("Model · ← / → or type to find".into(), String::new()),
                ("Reasoning · ← / →".into(), String::new()),
            ],
            "Create",
        );
        self.update(&mut form);
        form
    }

    fn update(&self, form: &mut Form) {
        let node = &self.catalog.nodes[self.selected[0]];
        for (index, name) in [
            format!("{}@{}", node.ssh.user, node.ssh.host),
            self.catalog.templates[self.selected[1]].name.clone(),
            self.harness().name_in_picker(),
        ]
        .into_iter()
        .enumerate()
        {
            form.fields[index + 2].1 = TextInput::new(name);
        }
        self.model.update(form, 5);
    }

    pub fn cycle(&mut self, form: &mut Form, delta: isize) {
        if form.focus >= 5 {
            self.model.cycle(form.focus == 5, delta);
        } else {
            let index = form.focus - 2;
            let count = match index {
                0 => self.catalog.nodes.len(),
                1 => self.catalog.templates.len(),
                _ => self.harnesses().count(),
            };
            self.selected[index] = wrap(self.selected[index], delta, count);
            if index == 1 {
                self.selected[2] = 0;
            }
            self.reset_model();
        }
        self.update(form);
    }

    pub fn draft(&self, form: &Form) -> Result<InstanceDraft> {
        let label = form.fields[0].1.text().trim();
        let workspace = form.fields[1].1.text().trim();
        ensure!(
            !label.is_empty() && !workspace.is_empty(),
            "Enter a label and workspace"
        );
        let settings = self
            .model
            .selection()
            .filter(|choice| *choice != self.harness().defaults());
        Ok(InstanceDraft {
            node_id: self.catalog.nodes[self.selected[0]].id.clone(),
            label: label.into(),
            group_id: self.catalog.group_id.clone(),
            template_id: self.catalog.templates[self.selected[1]].id.clone(),
            harness_id: self.harness().id.clone(),
            workspace: workspace.into(),
            settings,
        })
    }
}

impl App {
    pub(super) fn model_settings_available(&self) -> bool {
        self.can_send()
            && self
                .current()
                .is_some_and(|instance| matches!(instance.connector.as_str(), "codex" | "opencode"))
            && self.draft().is_none_or(|draft| draft.pending.is_none())
    }

    pub(super) fn model_settings_form(&mut self) {
        if self.write.is_some() || !self.model_settings_available() {
            return;
        }
        let Some(client) = self.client.clone() else {
            return;
        };
        let Some(id) = self.current().map(|instance| instance.id.clone()) else {
            return;
        };
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Settings(Box::new(
                SettingsEditor::load(&client, &id).await?,
            )))
        }));
    }

    pub(super) fn scope(&self) -> Option<Scope> {
        let instance = self.current()?;
        Some((self.endpoint_identity.clone(), instance.id.clone()))
    }

    pub(super) fn can_send(&self) -> bool {
        self.has_action("send")
    }

    pub(super) fn has_action(&self, action: &str) -> bool {
        self.coding
            .as_ref()
            .is_some_and(|state| state.actions.iter().any(|a| a == action))
    }

    pub(super) fn draft(&self) -> Option<&Draft> {
        self.drafts.get(&self.scope()?)
    }

    pub(super) fn draft_mut(&mut self) -> Option<&mut Draft> {
        let scope = self.scope()?;
        Some(self.drafts.entry(scope).or_default())
    }

    pub(super) fn clear_thread(&mut self) {
        self.reading = false;
        self.inspected = None;
        self.coding = None;
        self.live.close();
        self.timeline = Default::default();
        self.managed.clear();
        self.live_dialog = None;
        self.control_status = None;
        self.poll_at = None;
        self.composing = false;
        self.prepared = false;
    }

    pub(super) fn poll_thread(&mut self) {
        self.poll_at = None;
        let Some((client, instance)) = self.client.clone().zip(self.current()) else {
            return;
        };
        let id = instance.id.clone();
        let refresh_instance = instance.status == "provisioning";
        self.job = Some(tokio::spawn(async move {
            let state = client.get(&format!("instances/{id}/coding")).await?;
            let instance = if refresh_instance {
                Some(Box::new(client.get(&format!("instances/{id}")).await?))
            } else {
                None
            };
            Ok(Reply::Coding(state, instance))
        }));
    }

    pub(super) fn create_form(&mut self) {
        if !self.coding_enabled || self.write.is_some() {
            return;
        }
        let Some(client) = self.client.clone() else {
            return;
        };
        self.stop_read();
        self.error = None;
        self.job = Some(tokio::spawn(async move {
            Ok(Reply::Catalog(Box::new(Creation::load(&client).await?)))
        }));
    }

    pub(super) fn can_edit_draft(&self) -> bool {
        if self
            .current()
            .is_none_or(|instance| instance.status == "ended")
        {
            return false;
        }
        self.can_send()
            || self.draft().is_some() && self.managed.target.is_none()
            || self.current().is_some_and(|instance| {
                matches!(
                    instance.base_group.as_str(),
                    "direct" | "wingman" | "coordinator"
                ) && self.coding_enabled
            })
    }

    pub(super) fn compose(&mut self) {
        if self.can_edit_draft() && self.draft().is_none_or(|draft| draft.pending.is_none()) {
            self.draft_mut();
            self.composing = true;
        }
    }

    pub(super) fn send(&mut self) {
        if !self.reading || self.write.is_some() {
            return;
        }
        let Some((client, scope)) = self.client.clone().zip(self.scope()) else {
            return;
        };
        let can_send = self.can_send();
        if !can_send && self.draft().is_none_or(|draft| draft.pending.is_none()) {
            return;
        }
        let Some(draft) = self.draft_mut() else {
            return;
        };
        let retry = draft.pending.is_some();
        if !retry {
            if draft.text.text().trim().is_empty() && draft.attachments.is_empty() {
                return;
            }
            draft.pending = Some(PendingInput::new(
                draft.text.text().to_owned(),
                draft.attachments.clone(),
            ));
        }
        let pending = draft.pending.clone().expect("pending turn");
        self.composing = false;
        self.error = None;
        self.write = Some(tokio::spawn(async move {
            let result = transmit(&client, &scope.1, &pending, retry).await;
            WriteReply::Sent(scope, result)
        }));
    }

    pub(super) fn attach(&mut self) {
        if !self.reading
            || self.write.is_some()
            || (!self.can_send() && !self.managed.attachments_enabled())
            || self.draft().is_some_and(|draft| draft.pending.is_some())
            || self
                .scope()
                .is_some_and(|scope| self.pending_managed.contains_key(&scope))
        {
            return;
        }
        if self.file_store.url.is_none() {
            self.error = Some("Configure a File Store URL in the selected profile".into());
            return;
        }
        self.form_mode = FormMode::Attachment;
        self.form = Some(Form::new(
            "Attach a local file",
            [("Path".into(), String::new())],
            "Upload",
        ));
    }

    pub(super) fn write_reply(&mut self, reply: WriteReply) {
        match reply {
            WriteReply::Settings(Ok(instance)) => {
                if self
                    .current()
                    .is_some_and(|current| current.id == instance.id)
                {
                    self.inspected = Some(instance);
                }
                self.model_settings = None;
                self.form = None;
                self.compose();
            }
            WriteReply::Settings(Err(error)) => {
                if rejection(&error) {
                    self.form = None;
                    self.model_settings = None;
                }
                self.error = Some(error.to_string());
            }
            WriteReply::Live(scope, result) => self.live_reply(scope, result),
            WriteReply::Managed(scope, result) => self.managed_reply(scope, result),
            WriteReply::Sent(scope, Ok(receipt)) => {
                self.drafts.remove(&scope);
                if self.reading && self.scope().as_ref() == Some(&scope) {
                    if !self.live.connected {
                        if let Some(state) = &mut self.coding {
                            state.actions.clear();
                            state.turn = Some(receipt);
                        }
                        self.poll_at = Some(Instant::now());
                    }
                    self.load_transcript(Direction::First);
                }
            }
            WriteReply::Sent(scope, Err(error)) => {
                let rejected = rejection(&error);
                if rejected && let Some(draft) = self.drafts.get_mut(&scope) {
                    draft.pending = None;
                }
                if self.reading && self.scope().as_ref() == Some(&scope) {
                    self.error = Some(if rejected {
                        error.to_string()
                    } else {
                        format!("Send outcome unknown · Ctrl-S recover · {error}")
                    });
                    self.poll_at = Some(Instant::now());
                }
            }
            WriteReply::Attached(scope, result) => match result {
                Ok(file) => self.drafts.entry(scope).or_default().attachments.push(file),
                Err(error) => self.error = Some(error.to_string()),
            },
            WriteReply::Created(Ok(instance)) => {
                self.creation = None;
                self.form = None;
                self.history = false;
                self.open_thread(instance);
                self.compose();
            }
            WriteReply::Created(Err(error)) => {
                if rejection(&error)
                    && let Some(creation) = &mut self.creation
                {
                    creation.pending = None;
                }
                self.error = Some(error.to_string());
            }
        }
    }
}
