//! Custom catalog drafts retain their baseline while fresh revisions are read.

use crate::{
    command::Request,
    directory::Collection,
    model::{Definition, Template},
};
use anyhow::{Result, bail};
use reqwest::Method;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use tokio::{sync::mpsc, task::JoinHandle};
use wingman_terminal::{
    api::{Page, ServiceClient, Versioned},
    reader::Reader,
    textarea::TextArea,
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Mode {
    Add,
    Clone,
    Edit,
    Remove,
}

#[derive(Clone, Copy, Eq, PartialEq)]
pub enum Kind {
    Text,
    Multiline,
    Choice,
    Templates,
}

#[derive(Clone, Copy)]
pub struct Field {
    pub key: &'static str,
    pub label: &'static str,
    pub kind: Kind,
}

const NAME: Field = Field {
    key: "name",
    label: "Name",
    kind: Kind::Text,
};
const DESCRIPTION: Field = Field {
    key: "description",
    label: "Description",
    kind: Kind::Multiline,
};
const TEMPLATES: Field = Field {
    key: "compatible_template_ids",
    label: "Compatible templates",
    kind: Kind::Templates,
};
pub const GROUP_FIELDS: [Field; 4] = [
    NAME,
    DESCRIPTION,
    Field {
        key: "base_group",
        label: "Base responsibility",
        kind: Kind::Choice,
    },
    TEMPLATES,
];
pub const HARNESS_FIELDS: [Field; 7] = [
    NAME,
    DESCRIPTION,
    Field {
        key: "connector",
        label: "Coding tool connector",
        kind: Kind::Choice,
    },
    Field {
        key: "instructions",
        label: "Instructions",
        kind: Kind::Multiline,
    },
    Field {
        key: "default_model",
        label: "Default model",
        kind: Kind::Choice,
    },
    Field {
        key: "default_effort",
        label: "Reasoning effort",
        kind: Kind::Choice,
    },
    TEMPLATES,
];

pub enum Screen {
    Fields,
    Review,
    Templates {
        selected: usize,
    },
    Choices {
        index: usize,
        selected: usize,
    },
    Text {
        index: usize,
        buffer: TextArea,
        focus: usize,
    },
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Action {
    Field(usize),
    Review,
    Save,
    Back,
    Cancel,
    Refresh,
    Retry,
    ToggleTemplate(String),
    NextTemplates,
    FirstTemplates,
    Choose(usize, String),
    Custom(usize),
    MoreSuggestions,
    TextFocus,
    TextSave,
    TextCancel,
}

pub struct Snapshot {
    pub current: Option<Versioned<Definition>>,
    pub templates: Page<Template>,
    pub harnesses: Page<Definition>,
}
pub struct Reply {
    pub serial: u64,
    pub generation: u64,
    pub result: Result<Snapshot>,
}

pub struct Catalog {
    pub serial: u64,
    pub collection: Collection,
    pub mode: Mode,
    pub source: Option<Definition>,
    pub current: Option<Versioned<Definition>>,
    pub original: Value,
    pub draft: Value,
    pub dirty: bool,
    pub initialized: bool,
    pub screen: Screen,
    pub selected: usize,
    pub reader: Reader,
    pub templates: Option<Page<Template>>,
    pub harnesses: Option<Page<Definition>>,
    pub loading: bool,
    pub error: Option<String>,
    template_cursor: Option<String>,
    harness_cursor: Option<String>,
    generation: u64,
    job: Option<JoinHandle<()>>,
}

fn draft(collection: Collection, source: Option<&Definition>, cloned: bool) -> Value {
    let mut value = source.map(|source| source.editable(collection == Collection::Groups))
        .unwrap_or_else(|| if collection == Collection::Groups {
            json!({"name": "", "description": "", "base_group": "drone", "compatible_template_ids": []})
        } else { json!({"name": "", "description": "", "connector": "opencode", "instructions": "",
            "default_model": "", "default_effort": "", "compatible_template_ids": []}) });
    if cloned {
        value["name"] = json!(format!(
            "{} copy",
            source.map_or("", |source| source.name.as_str())
        ));
    }
    value
}

impl Catalog {
    pub fn template_rows(&self) -> Vec<(String, String)> {
        let mut rows = self
            .templates
            .as_ref()
            .map(|page| {
                page.items
                    .iter()
                    .map(|template| (template.id.clone(), template.name.clone()))
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        for id in self.selected_templates() {
            if !rows.iter().any(|(present, _)| present == &id) {
                rows.push((id.clone(), format!("{id} · selected on another page")));
            }
        }
        rows
    }

    pub fn new(
        serial: u64,
        collection: Collection,
        mode: Mode,
        source: Option<Definition>,
    ) -> Result<Self> {
        if !matches!(collection, Collection::Groups | Collection::Harnesses) {
            bail!("Choose Groups or Harnesses");
        }
        if mode != Mode::Add && source.is_none() {
            bail!("Open the exact definition first");
        }
        if matches!(mode, Mode::Edit | Mode::Remove)
            && source
                .as_ref()
                .is_some_and(|source| source.origin != "custom" || source.retired_at.is_some())
        {
            bail!("Built-in and retired definitions cannot be edited or removed");
        }
        let original = draft(collection, source.as_ref(), false);
        let draft = draft(collection, source.as_ref(), mode == Mode::Clone);
        Ok(Self {
            serial,
            collection,
            mode,
            source,
            current: None,
            original,
            draft,
            dirty: false,
            initialized: false,
            screen: if mode == Mode::Remove {
                Screen::Review
            } else {
                Screen::Fields
            },
            selected: 0,
            reader: Reader::default(),
            templates: None,
            harnesses: None,
            loading: false,
            error: None,
            template_cursor: None,
            harness_cursor: None,
            generation: 0,
            job: None,
        })
    }

    pub fn fields(&self) -> &'static [Field] {
        if self.collection == Collection::Groups {
            &GROUP_FIELDS
        } else {
            &HARNESS_FIELDS
        }
    }

    pub fn value(&self, index: usize) -> &str {
        self.draft[self.fields()[index].key].as_str().unwrap_or("")
    }

    pub fn set(&mut self, index: usize, value: String) {
        let key = self.fields()[index].key;
        self.draft[key] = json!(value);
        self.dirty = true;
    }

    pub fn selected_templates(&self) -> BTreeSet<String> {
        self.draft["compatible_template_ids"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_owned)
            .collect()
    }

    pub fn toggle_template(&mut self, id: String) {
        let mut selected = self.selected_templates();
        if !selected.remove(&id) {
            selected.insert(id);
        }
        self.draft["compatible_template_ids"] = json!(selected);
        self.dirty = true;
    }

    pub fn choices(&self, index: usize) -> Vec<String> {
        let key = self.fields()[index].key;
        if key == "base_group" {
            return [
                "wingman",
                "coordinator",
                "project_manager",
                "drone",
                "direct",
            ]
            .map(str::to_owned)
            .to_vec();
        }
        let mut options = BTreeSet::new();
        let connector = self.draft["connector"].as_str().unwrap_or("");
        let model = self.draft["default_model"].as_str().unwrap_or("");
        if let Some(page) = &self.harnesses {
            for definition in &page.items {
                let observed = definition
                    .fields
                    .get("supported_settings")
                    .and_then(Value::as_array);
                if key == "connector" {
                    if observed.is_some_and(|settings| !settings.is_empty())
                        && let Some(connector) =
                            definition.fields.get("connector").and_then(Value::as_str)
                    {
                        options.insert(connector.to_owned());
                    }
                } else if definition.fields.get("connector").and_then(Value::as_str)
                    == Some(connector)
                {
                    for setting in observed.into_iter().flatten() {
                        if key == "default_model"
                            && let Some(model) = setting["model"].as_str()
                        {
                            options.insert(model.to_owned());
                        }
                        if key == "default_effort" && setting["model"].as_str() == Some(model) {
                            for effort in setting["efforts"]
                                .as_array()
                                .into_iter()
                                .flatten()
                                .filter_map(Value::as_str)
                            {
                                options.insert(effort.to_owned());
                            }
                        }
                    }
                }
            }
        }
        options.into_iter().collect()
    }

    pub fn refresh(&mut self, client: ServiceClient, sender: mpsc::Sender<Reply>) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
        self.generation += 1;
        self.loading = true;
        self.error = None;
        let (serial, generation, collection) = (self.serial, self.generation, self.collection);
        let id = self.source.as_ref().map(|source| source.id.clone());
        let templates = crate::model::query_path(
            "templates",
            &Default::default(),
            self.template_cursor.as_deref(),
        );
        let harnesses = crate::model::query_path(
            "harnesses",
            &Default::default(),
            self.harness_cursor.as_deref(),
        );
        self.job = Some(tokio::spawn(async move {
            let result = async {
                let current = async {
                    if let Some(id) = id {
                        Ok(Some(
                            client.read(&format!("{}/{id}", collection.path())).await?,
                        ))
                    } else {
                        Ok::<_, anyhow::Error>(None)
                    }
                };
                let (current, templates, harnesses) =
                    tokio::try_join!(current, client.get(&templates), client.get(&harnesses))?;
                Ok(Snapshot {
                    current,
                    templates,
                    harnesses,
                })
            }
            .await;
            let _ = sender
                .send(Reply {
                    serial,
                    generation,
                    result,
                })
                .await;
        }));
    }

    pub fn accept(&mut self, reply: Reply) -> bool {
        if self.serial != reply.serial || self.generation != reply.generation {
            return false;
        }
        self.loading = false;
        match reply.result {
            Ok(snapshot) => {
                if let Some(current) = &snapshot.current {
                    if !self.initialized && !self.dirty {
                        self.original =
                            current.data.editable(self.collection == Collection::Groups);
                        self.draft = draft(
                            self.collection,
                            Some(&current.data),
                            self.mode == Mode::Clone,
                        );
                    }
                    self.source = Some(current.data.clone());
                }
                self.current = snapshot.current;
                self.templates = Some(snapshot.templates);
                self.harnesses = Some(snapshot.harnesses);
                self.error = None;
                self.initialized = true;
            }
            Err(error) => self.error = Some(format!("{error:#}")),
        }
        true
    }

    pub fn page_templates(&mut self, first: bool) -> bool {
        if self.loading {
            return false;
        }
        if first {
            self.template_cursor = None;
        } else {
            let Some(cursor) = self
                .templates
                .as_ref()
                .and_then(|page| page.next_cursor.clone())
            else {
                return false;
            };
            self.template_cursor = Some(cursor);
        }
        self.screen = Screen::Templates { selected: 0 };
        true
    }

    pub fn more_suggestions(&mut self) -> bool {
        if self.loading {
            return false;
        }
        let Some(cursor) = self
            .harnesses
            .as_ref()
            .and_then(|page| page.next_cursor.clone())
        else {
            return false;
        };
        self.harness_cursor = Some(cursor);
        true
    }

    pub fn validate(&self) -> Result<()> {
        let name = self.draft["name"].as_str().unwrap_or("");
        if name.trim().is_empty() || name.chars().count() > 200 {
            bail!("Enter a name of 1–200 characters");
        }
        if self.selected_templates().is_empty() {
            bail!("Choose at least one compatible template");
        }
        for key in if self.collection == Collection::Groups {
            vec!["base_group"]
        } else {
            vec!["connector", "default_model", "default_effort"]
        } {
            if self.draft[key]
                .as_str()
                .is_none_or(|value| value.trim().is_empty())
            {
                bail!("Complete {key}");
            }
        }
        Ok(())
    }

    pub fn request(&self, client: ServiceClient) -> Result<Request> {
        if self.loading || self.error.is_some() || !self.initialized {
            bail!("Refresh catalog data before saving");
        }
        if self.mode != Mode::Remove {
            self.validate()?;
        }
        let collection = self.collection.path();
        let actor = json!({"kind": "commander"});
        if self.mode == Mode::Add {
            return Ok(Request::new(
                client,
                Method::POST,
                collection.into(),
                json!({"actor": actor, "definition": self.draft}),
                None,
            ));
        }
        let current = self
            .current
            .as_ref()
            .ok_or_else(|| anyhow::anyhow!("Refresh the exact source definition"))?;
        let source = &current.data;
        let path = format!("{collection}/{}", source.id);
        if self.mode == Mode::Clone {
            return Ok(Request::new(
                client,
                Method::POST,
                format!("{path}/clones"),
                json!({"actor": actor, "source_revision": source.revision, "overrides": self.draft}),
                None,
            ));
        }
        if source.origin != "custom" || source.retired_at.is_some() {
            bail!("Built-in and retired definitions are protected");
        }
        if self.mode == Mode::Remove && source.live_usage > 0 {
            bail!("Live instances still reference this definition");
        }
        let etag = current
            .etag
            .clone()
            .ok_or_else(|| anyhow::anyhow!("Refresh the source revision tag"))?;
        if self.mode == Mode::Edit {
            let changes = self
                .draft
                .as_object()
                .unwrap()
                .iter()
                .filter(|(key, value)| self.original[*key] != **value)
                .map(|(key, value)| (key.clone(), value.clone()))
                .collect::<serde_json::Map<_, _>>();
            if changes.is_empty() {
                bail!("No changed fields to save");
            }
            Ok(Request::new(
                client,
                Method::PATCH,
                path,
                json!({"actor": actor, "changes": changes}),
                Some(etag),
            ))
        } else {
            Ok(Request::new(
                client,
                Method::DELETE,
                path,
                json!({"actor": actor}),
                Some(etag),
            ))
        }
    }

    pub fn review(&self) -> String {
        let mut text = format!("{:?} {}\n", self.mode, self.collection.label());
        if let Some(current) = &self.current {
            text.push_str(&format!(
                "{} · {} · revision {} · {} live instances\nID: {}\n",
                current.data.name,
                current.data.origin,
                current.data.revision,
                current.data.live_usage,
                current.data.id
            ));
        }
        if self.mode == Mode::Remove {
            text.push_str(
                "\nRetire this custom definition. Historical bindings remain available.\n",
            );
        } else {
            text.push_str("\nChanges apply to future bindings. Existing instances keep their bound revisions.\n");
            if self.mode == Mode::Edit {
                text.push_str("Only changed draft fields are applied. Unedited server fields are preserved.\n");
            }
            for field in self.fields() {
                let before = &self.original[field.key];
                let after = &self.draft[field.key];
                let server = self
                    .current
                    .as_ref()
                    .map(|current| current.data.editable(self.collection == Collection::Groups));
                if before != after || self.mode != Mode::Edit {
                    text.push_str(&format!(
                        "\n{}\nBefore: {}\nDraft: {}\n",
                        field.label, before, after
                    ));
                }
                if let Some(server) = server
                    && server[field.key] != *before
                {
                    text.push_str(&format!(
                        "Current server {}: {}\n",
                        field.label, server[field.key]
                    ));
                }
            }
        }
        text
    }
}

impl Drop for Catalog {
    fn drop(&mut self) {
        if let Some(job) = self.job.take() {
            job.abort();
        }
    }
}
