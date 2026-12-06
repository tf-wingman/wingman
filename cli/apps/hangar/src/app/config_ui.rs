use super::*;
use config::{Action as ConfigAction, Screen};
use wingman_terminal::{api::Reference, textarea::TextArea};

impl App {
    pub(super) fn refresh_config(&mut self) {
        let Some(client) = self.client.clone() else {
            self.connect(true);
            return;
        };
        if self.configuration.target.is_none() {
            let Some(target) = self.meta.as_ref().and_then(|meta| meta.node.clone()) else {
                self.error = Some("Hangar metadata has no connected node identity".into());
                return;
            };
            if let Err(error) = self.configuration.select(target, None) {
                self.error = Some(format!("{error:#}"));
                return;
            }
        }
        self.configuration.load(client, self.config_sender.clone());
    }

    pub(super) fn guard_config_departure(&mut self, action: &Action) -> Result<bool> {
        let leaving = matches!(action, Action::Navigate(index) if *index != 5)
            || matches!(
                action,
                Action::Connection
                    | Action::Quit
                    | Action::AddNode
                    | Action::RemoveNode
                    | Action::CatalogOpen(_)
                    | Action::MetricDrill(_)
                    | Action::Configuration(ConfigAction::Targets | ConfigAction::SelectTarget(_))
            );
        if !leaving || !self.configuration.locked() {
            return Ok(false);
        }
        if self.configuration.saving {
            bail!("Resolve the original Config command at its original target before leaving");
        }
        if self.configuration.awaiting_readback() {
            bail!("Refresh Config readback at the original node before leaving");
        }
        if let Some(form) = self.form.take() {
            self.suspended_form = Some((self.form_kind, form));
        }
        self.navigation = false;
        self.palette = None;
        self.config_departure = Some(action.clone());
        self.form_kind = FormKind::ConfigDeparture;
        self.form = Some(Form::new(
            "Apply on Config or discard its unsubmitted draft?",
            [],
            "Discard draft",
        ));
        self.pointer.clear();
        self.keyboard_focus = None;
        Ok(true)
    }

    pub(super) fn config_action(&mut self, action: ConfigAction) -> Result<()> {
        if self.configuration.saving && !matches!(action, ConfigAction::Retry) {
            bail!("Retry the original Config command before editing or changing its target");
        }
        if self.configuration.awaiting_readback()
            && !matches!(action, ConfigAction::Refresh | ConfigAction::Back)
        {
            bail!("Refresh the accepted Config revision's readback before editing");
        }
        match action {
            ConfigAction::Targets => {
                self.configuration.screen = Screen::Targets;
                if let Some(client) = self.client.clone() {
                    self.directories.get_mut(&Collection::Nodes).unwrap().load(
                        client,
                        self.directory_sender.clone(),
                        true,
                    );
                }
                self.keyboard_focus = None;
            }
            ConfigAction::SelectTarget(id) => {
                let directory = &self.directories[&Collection::Nodes];
                let Some(Record::Node(node)) = directory
                    .page
                    .as_ref()
                    .and_then(|page| page.items.iter().find(|record| record.id() == id))
                    .cloned()
                else {
                    bail!("Choose a visible node");
                };
                if node.retired_at.is_some() {
                    bail!("This node's membership is retired");
                }
                self.configuration.select(
                    Reference {
                        id: node.id.clone(),
                        label: Some(node.name()),
                    },
                    Some(node),
                )?;
                self.command.clear_error();
                self.error = None;
                self.refresh_config();
                self.keyboard_focus = None;
            }
            ConfigAction::NextTargets
            | ConfigAction::PreviousTargets
            | ConfigAction::FirstTargets => {
                let directory = self.directories.get_mut(&Collection::Nodes).unwrap();
                let moved = match action {
                    ConfigAction::NextTargets => directory.next_page(),
                    ConfigAction::PreviousTargets => directory.previous_page(),
                    _ => {
                        directory.first();
                        true
                    }
                };
                if moved && let Some(client) = self.client.clone() {
                    directory.load(client, self.directory_sender.clone(), true);
                }
                self.keyboard_focus = None;
            }
            ConfigAction::Edit(key) => {
                if self.configuration.loading {
                    bail!("Wait for the selected node's Config read");
                }
                let setting = self
                    .configuration
                    .setting_key(&key)
                    .ok_or_else(|| anyhow::anyhow!("Load this setting first"))?;
                if !setting.mutable || setting.kind == "secret" {
                    bail!("This setting is read-only");
                }
                let (kind, label, choices, value) = (
                    setting.kind.clone(),
                    setting.label.clone(),
                    setting.choices.clone(),
                    self.configuration.value_key(&key),
                );
                self.configuration.edit_key = Some(key.clone());
                if kind == "object" {
                    self.configuration.screen = Screen::Object {
                        key,
                        buffer: TextArea::new(value),
                        focus: 0,
                    };
                } else if kind == "boolean"
                    || choices.as_ref().is_some_and(|choices| !choices.is_empty())
                {
                    self.configuration.screen = Screen::Choices { key, selected: 0 };
                } else {
                    self.form_kind = FormKind::ConfigValue;
                    self.form = Some(Form::new(&label, [(label.clone(), value)], "Keep value"));
                }
                self.keyboard_focus = None;
            }
            ConfigAction::Choose(key, value) => {
                self.configuration.set_key(&key, &value)?;
                self.configuration.screen = Screen::Settings;
                self.error = None;
                self.keyboard_focus = None;
            }
            ConfigAction::Drift => {
                self.configuration.screen = Screen::Drift;
                self.configuration.reader.start();
                self.keyboard_focus = None;
            }
            ConfigAction::Review => {
                if self.configuration.draft.is_empty() {
                    bail!("No Config changes to review");
                }
                self.configuration.screen = Screen::Review;
                self.configuration.reader.start();
                self.error = None;
                self.keyboard_focus = None;
            }
            ConfigAction::Apply => {
                let Some(client) = self.client.clone() else {
                    bail!("Reconnect to Hangar first");
                };
                let request = self.configuration.request(client)?;
                self.configuration.saving = true;
                self.command.clear_error();
                self.error = None;
                self.command.start(request, self.command_sender.clone());
            }
            ConfigAction::Retry => {
                self.error = None;
                self.command.retry(self.command_sender.clone());
            }
            ConfigAction::Refresh => {
                if matches!(self.configuration.screen, Screen::Targets) {
                    if let Some(client) = self.client.clone() {
                        let directory = self.directories.get_mut(&Collection::Nodes).unwrap();
                        if directory.expired {
                            directory.first();
                        }
                        directory.load(client, self.directory_sender.clone(), false);
                    } else {
                        self.connect(true);
                    }
                } else {
                    self.refresh_config();
                }
                self.error = None;
            }
            ConfigAction::Back => {
                self.configuration.screen = Screen::Settings;
                self.keyboard_focus = None;
            }
            ConfigAction::Discard => {
                if self.configuration.locked() {
                    self.config_departure = Some(Action::Navigate(5));
                    self.form_kind = FormKind::ConfigDeparture;
                    self.form = Some(Form::new(
                        "Discard this node's unsubmitted Config draft?",
                        [],
                        "Discard draft",
                    ));
                }
            }
            ConfigAction::ObjectFocus => {
                if let Screen::Object { focus, .. } = &mut self.configuration.screen {
                    *focus = 0;
                }
            }
            ConfigAction::ObjectSave => {
                if let Screen::Object { key, buffer, .. } = &self.configuration.screen {
                    let (key, text) = (key.clone(), buffer.text().to_owned());
                    self.configuration.set_key(&key, &text)?;
                    self.configuration.screen = Screen::Settings;
                    self.configuration.edit_key = None;
                    self.error = None;
                    self.keyboard_focus = None;
                }
            }
            ConfigAction::ObjectCancel => {
                self.configuration.screen = Screen::Settings;
                self.configuration.edit_key = None;
            }
        }
        Ok(())
    }

    pub(super) fn config_command_reply(
        &mut self,
        result: Option<&serde_json::Value>,
        original: command::Request,
    ) {
        if let Some(result) = result {
            match self.configuration.acknowledged(result) {
                Ok(()) => self
                    .configuration
                    .load(original.client, self.config_sender.clone()),
                Err(error) => {
                    self.command.pending = Some(original);
                    self.command.error = Some(format!(
                        "Incompatible Config acknowledgement: {error:#}. Retry the same command."
                    ));
                    self.configuration.saving = true;
                }
            }
        } else if !self.command.locked() {
            self.configuration.saving = false;
            self.configuration
                .load(original.client, self.config_sender.clone());
        }
    }

    pub(super) fn config_choices(&self, key: &str) -> Vec<String> {
        self.configuration
            .setting_key(key)
            .map(|setting| {
                if setting.kind == "boolean" {
                    vec!["true".into(), "false".into()]
                } else {
                    setting.choices.clone().unwrap_or_default()
                }
            })
            .unwrap_or_default()
    }

    pub(super) fn config_move(&mut self, delta: isize) {
        self.keyboard_focus = None;
        let choices_count = if let Screen::Choices { key, .. } = &self.configuration.screen {
            self.config_choices(key).len()
        } else {
            0
        };
        match &mut self.configuration.screen {
            Screen::Targets => self
                .directories
                .get_mut(&Collection::Nodes)
                .unwrap()
                .move_selection(delta),
            Screen::Settings => {
                let count = self
                    .configuration
                    .version
                    .as_ref()
                    .map_or(0, |version| version.data.settings.len());
                self.configuration.selected = self
                    .configuration
                    .selected
                    .saturating_add_signed(delta)
                    .min(count.saturating_sub(1));
            }
            Screen::Choices { selected, .. } => {
                *selected = selected
                    .saturating_add_signed(delta)
                    .min(choices_count.saturating_sub(1))
            }
            Screen::Review | Screen::Drift => self
                .configuration
                .reader
                .scroll(delta, self.detail_area.height.saturating_sub(2).into()),
            Screen::Object { buffer, .. } => {
                for _ in 0..delta.unsigned_abs() {
                    buffer.key(KeyEvent::new(
                        if delta < 0 {
                            KeyCode::Up
                        } else {
                            KeyCode::Down
                        },
                        KeyModifiers::NONE,
                    ));
                }
            }
        }
        self.dirty = true;
    }

    pub(super) fn config_click(&mut self, position: Position) {
        if let Screen::Object { buffer, focus, .. } = &mut self.configuration.screen {
            *focus = 0;
            buffer.click(
                usize::from(position.x.saturating_sub(self.detail_area.x)),
                usize::from(position.y.saturating_sub(self.detail_area.y)),
                self.detail_area.width.into(),
            );
        }
    }

    pub(super) fn config_key(&mut self, key: KeyEvent) -> bool {
        if let Screen::Object { buffer, focus, .. } = &mut self.configuration.screen {
            match key.code {
                KeyCode::Esc => self.action(Action::Configuration(ConfigAction::ObjectCancel)),
                KeyCode::F(2) => self.action(Action::Configuration(ConfigAction::ObjectSave)),
                KeyCode::Char('s') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                    self.action(Action::Configuration(ConfigAction::ObjectSave))
                }
                KeyCode::Tab => *focus = (*focus + 1) % 3,
                KeyCode::BackTab => *focus = (*focus + 2) % 3,
                KeyCode::Enter if *focus > 0 => {
                    let action = if *focus == 1 {
                        ConfigAction::ObjectSave
                    } else {
                        ConfigAction::ObjectCancel
                    };
                    self.action(Action::Configuration(action));
                }
                _ if *focus == 0 => buffer.key(key),
                KeyCode::Char('q') => self.action(Action::Quit),
                _ => {}
            }
            self.dirty = true;
            return true;
        }
        let action = match key.code {
            KeyCode::Tab | KeyCode::BackTab => {
                self.focus_control(key.code == KeyCode::BackTab);
                return true;
            }
            KeyCode::Up | KeyCode::Char('k') => {
                self.config_move(-1);
                return true;
            }
            KeyCode::Down | KeyCode::Char('j') => {
                self.config_move(1);
                return true;
            }
            KeyCode::Home | KeyCode::End => {
                let end = key.code == KeyCode::End;
                let field_count = self
                    .configuration
                    .version
                    .as_ref()
                    .map_or(0, |version| version.data.settings.len());
                let choice_count = if let Screen::Choices { key, .. } = &self.configuration.screen {
                    self.config_choices(key).len()
                } else {
                    0
                };
                match &mut self.configuration.screen {
                    Screen::Settings => {
                        self.configuration.selected = if end {
                            field_count.saturating_sub(1)
                        } else {
                            0
                        }
                    }
                    Screen::Targets => {
                        let directory = self.directories.get_mut(&Collection::Nodes).unwrap();
                        directory.selected = if end {
                            directory
                                .page
                                .as_ref()
                                .map_or(0, |page| page.items.len().saturating_sub(1))
                        } else {
                            0
                        };
                    }
                    Screen::Choices { selected, .. } => {
                        *selected = if end {
                            choice_count.saturating_sub(1)
                        } else {
                            0
                        }
                    }
                    Screen::Review | Screen::Drift => {
                        if end {
                            self.configuration
                                .reader
                                .end(self.detail_area.height.saturating_sub(2).into());
                        } else {
                            self.configuration.reader.start();
                        }
                    }
                    Screen::Object { .. } => {}
                }
                self.keyboard_focus = None;
                self.dirty = true;
                return true;
            }
            KeyCode::PageDown if matches!(self.configuration.screen, Screen::Targets) => {
                Some(Action::Configuration(ConfigAction::NextTargets))
            }
            KeyCode::PageUp if matches!(self.configuration.screen, Screen::Targets) => {
                Some(Action::Configuration(ConfigAction::PreviousTargets))
            }
            KeyCode::PageUp => {
                self.config_move(-10);
                return true;
            }
            KeyCode::PageDown => {
                self.config_move(10);
                return true;
            }
            KeyCode::Enter => {
                self.keyboard_focus
                    .clone()
                    .or_else(|| match &self.configuration.screen {
                        Screen::Targets => {
                            self.directories[&Collection::Nodes]
                                .current()
                                .map(|record| {
                                    Action::Configuration(ConfigAction::SelectTarget(
                                        record.id().into(),
                                    ))
                                })
                        }
                        Screen::Settings => self
                            .configuration
                            .setting(self.configuration.selected)
                            .filter(|setting| setting.mutable && setting.kind != "secret")
                            .map(|setting| {
                                Action::Configuration(ConfigAction::Edit(setting.key.clone()))
                            }),
                        Screen::Choices { key, selected } => {
                            self.config_choices(key).get(*selected).map(|value| {
                                Action::Configuration(ConfigAction::Choose(
                                    key.clone(),
                                    value.clone(),
                                ))
                            })
                        }
                        _ => None,
                    })
            }
            KeyCode::Char('t') => Some(Action::Configuration(ConfigAction::Targets)),
            KeyCode::Char('e') => self
                .configuration
                .setting(self.configuration.selected)
                .map(|setting| Action::Configuration(ConfigAction::Edit(setting.key.clone()))),
            KeyCode::Char('g') => Some(Action::Configuration(ConfigAction::Drift)),
            KeyCode::Char('v') => Some(Action::Configuration(ConfigAction::Review)),
            KeyCode::Char('a') if matches!(self.configuration.screen, Screen::Review) => {
                Some(Action::Configuration(ConfigAction::Apply))
            }
            KeyCode::Char('d') => Some(Action::Configuration(ConfigAction::Discard)),
            KeyCode::Char('r') => Some(Action::Configuration(if self.configuration.saving {
                ConfigAction::Retry
            } else {
                ConfigAction::Refresh
            })),
            KeyCode::Esc if !matches!(self.configuration.screen, Screen::Settings) => {
                Some(Action::Configuration(ConfigAction::Back))
            }
            _ => return false,
        };
        if let Some(action) = action {
            self.action(action);
        }
        true
    }
}
