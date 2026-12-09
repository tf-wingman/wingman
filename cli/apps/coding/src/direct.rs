use crate::{App, Direction, FormMode, Reply, Scope, WriteReply};
use anyhow::{Context, Result, ensure};
use tokio::time::Instant;
use uuid::Uuid;
use wingman_client::{
    api::{ApiFailure, ServiceClient},
    coding::{
        Attachment, Group, Harness, InstanceDraft, Node, PendingInput, Template, TurnReceipt,
        directory,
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

pub struct Creation {
    nodes: Vec<Node>,
    templates: Vec<Template>,
    harnesses: Vec<Harness>,
    group: String,
    selected: [usize; 3],
    pub pending: Option<(Uuid, InstanceDraft)>,
}

impl Creation {
    pub async fn load(client: &ServiceClient) -> Result<Self> {
        let (mut nodes, groups, mut templates, mut harnesses) = tokio::try_join!(
            directory::<Node>(client, "nodes"),
            directory::<Group>(client, "groups"),
            directory::<Template>(client, "templates"),
            directory::<Harness>(client, "harnesses"),
        )?;
        let group = groups
            .into_iter()
            .find(|g| g.base_group == "direct" && g.origin == "built_in" && g.retired_at.is_none())
            .context("Hangar has no built-in Direct Coding group")?;
        nodes.retain(|n| n.retired_at.is_none());
        ensure!(!nodes.is_empty(), "Hangar has no active nodes");
        harnesses.retain(|h| h.retired_at.is_none());
        templates.retain(|t| {
            t.retired_at.is_none()
                && group.compatible_template_ids.contains(&t.id)
                && harnesses
                    .iter()
                    .any(|h| h.compatible_template_ids.contains(&t.id))
        });
        ensure!(
            !templates.is_empty(),
            "No direct template has a compatible harness"
        );
        Ok(Self {
            nodes,
            templates,
            harnesses,
            group: group.id,
            selected: [0; 3],
            pending: None,
        })
    }

    fn harnesses(&self) -> impl Iterator<Item = &Harness> {
        let template = &self.templates[self.selected[1]].id;
        self.harnesses
            .iter()
            .filter(move |h| h.compatible_template_ids.contains(template))
    }

    pub fn form(&self) -> Form {
        let mut form = Form::new(
            "New direct Coding instance",
            [
                ("Label".into(), String::new()),
                ("Workspace on the selected node".into(), String::new()),
                ("Node · ← / →".into(), String::new()),
                ("Template · ← / →".into(), String::new()),
                ("Harness · ← / →".into(), String::new()),
            ],
            "Create",
        );
        self.update(&mut form);
        form
    }

    fn update(&self, form: &mut Form) {
        let node = &self.nodes[self.selected[0]];
        let template = &self.templates[self.selected[1]];
        let harness = self
            .harnesses()
            .nth(self.selected[2])
            .expect("compatible harness");
        for (index, name) in [
            format!(
                "{}@{} · {}",
                node.ssh.user, node.ssh.host, node.reachability
            ),
            template.name.clone(),
            format!("{} · {}", harness.name, harness.connector),
        ]
        .into_iter()
        .enumerate()
        {
            form.fields[index + 2].1 = TextInput::new(name);
        }
    }

    pub fn cycle(&mut self, form: &mut Form, delta: isize) {
        let index = form.focus - 2;
        let count = match index {
            0 => self.nodes.len(),
            1 => self.templates.len(),
            _ => self.harnesses().count(),
        };
        self.selected[index] =
            (self.selected[index] as isize + delta).rem_euclid(count as isize) as usize;
        if index == 1 {
            self.selected[2] = 0;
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
        Ok(InstanceDraft {
            node_id: self.nodes[self.selected[0]].id.clone(),
            label: label.to_owned(),
            group_id: self.group.clone(),
            template_id: self.templates[self.selected[1]].id.clone(),
            harness_id: self
                .harnesses()
                .nth(self.selected[2])
                .expect("compatible harness")
                .id
                .clone(),
            workspace: workspace.to_owned(),
        })
    }
}

impl App {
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

    pub(super) fn compose(&mut self) {
        if self.can_send() && self.draft().is_none_or(|draft| draft.pending.is_none()) {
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
