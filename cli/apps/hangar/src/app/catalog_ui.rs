use super::*;
use catalog::{Action as CatalogAction, Catalog, Kind, Mode, Screen};
use wingman_terminal::textarea::TextArea;

impl App {
    pub(super) fn open_catalog(&mut self, mode: Mode) -> Result<()> {
        let Some(client) = self.client.clone() else {
            bail!("Connect to Hangar first");
        };
        let collection = self
            .collection()
            .ok_or_else(|| anyhow::anyhow!("Open Groups or Harnesses first"))?;
        let source = if mode == Mode::Add {
            None
        } else {
            let record = self
                .detail
                .as_ref()
                .or_else(|| self.directory().and_then(Directory::current));
            let Some(Record::Definition(definition)) = record else {
                bail!("Select a definition first");
            };
            Some(definition.clone())
        };
        self.dialog_serial += 1;
        let mut dialog = Catalog::new(self.dialog_serial, collection, mode, source)?;
        dialog.refresh(client, self.catalog_sender.clone());
        self.catalog = Some(dialog);
        self.command.clear_error();
        self.error = None;
        self.keyboard_focus = None;
        self.pointer.clear();
        Ok(())
    }

    pub(super) fn catalog_action(&mut self, action: CatalogAction) -> Result<()> {
        let Some(dialog) = &mut self.catalog else {
            return Ok(());
        };
        match action {
            CatalogAction::Field(index) => {
                let Some(field) = dialog.fields().get(index) else {
                    return Ok(());
                };
                dialog.selected = index;
                match field.kind {
                    Kind::Text => {
                        self.form_kind = FormKind::CatalogValue(index);
                        self.form = Some(Form::new(
                            field.label,
                            [(field.label.into(), dialog.value(index).into())],
                            "Keep value",
                        ));
                    }
                    Kind::Multiline => {
                        dialog.screen = Screen::Text {
                            index,
                            buffer: TextArea::new(dialog.value(index).into()),
                            focus: 0,
                        }
                    }
                    Kind::Choice => dialog.screen = Screen::Choices { index, selected: 0 },
                    Kind::Templates => dialog.screen = Screen::Templates { selected: 0 },
                }
                self.keyboard_focus = None;
            }
            CatalogAction::Review => {
                dialog.validate()?;
                self.error = None;
                dialog.screen = Screen::Review;
                dialog.reader.start();
                self.keyboard_focus = None;
            }
            CatalogAction::Save => {
                let Some(client) = self.client.clone() else {
                    bail!("Connect to Hangar first");
                };
                let request = dialog.request(client)?;
                self.command.clear_error();
                self.error = None;
                self.command.start(request, self.command_sender.clone());
            }
            CatalogAction::Refresh => {
                if let Some(client) = self.client.clone() {
                    dialog.refresh(client, self.catalog_sender.clone());
                }
                self.error = None;
            }
            CatalogAction::Retry => {
                self.error = None;
                self.command.retry(self.command_sender.clone());
            }
            CatalogAction::Back
                if !matches!(dialog.screen, Screen::Fields) && dialog.mode != Mode::Remove =>
            {
                dialog.screen = Screen::Fields;
                self.keyboard_focus = None;
            }
            CatalogAction::Back | CatalogAction::Cancel => {
                if dialog.dirty {
                    self.form_kind = FormKind::DiscardCatalog;
                    self.form = Some(Form::new("Discard catalog changes?", [], "Discard draft"));
                } else {
                    self.catalog = None;
                    self.error = None;
                    self.command.clear_error();
                }
            }
            CatalogAction::ToggleTemplate(id) => dialog.toggle_template(id),
            CatalogAction::NextTemplates | CatalogAction::FirstTemplates => {
                if dialog.page_templates(action == CatalogAction::FirstTemplates)
                    && let Some(client) = self.client.clone()
                {
                    dialog.refresh(client, self.catalog_sender.clone());
                }
                self.keyboard_focus = None;
            }
            CatalogAction::Choose(index, value) => {
                dialog.set(index, value);
                dialog.screen = Screen::Fields;
                self.keyboard_focus = None;
            }
            CatalogAction::Custom(index) => {
                let field = dialog.fields()[index];
                self.form_kind = FormKind::CatalogValue(index);
                self.form = Some(Form::new(
                    field.label,
                    [(field.label.into(), dialog.value(index).into())],
                    "Keep value",
                ));
            }
            CatalogAction::MoreSuggestions => {
                if dialog.more_suggestions()
                    && let Some(client) = self.client.clone()
                {
                    dialog.refresh(client, self.catalog_sender.clone());
                }
                if let Screen::Choices { selected, .. } = &mut dialog.screen {
                    *selected = 0;
                }
                self.keyboard_focus = None;
            }
            CatalogAction::TextSave => {
                if let Screen::Text { index, buffer, .. } = &dialog.screen {
                    let (index, text) = (*index, buffer.text().to_owned());
                    dialog.set(index, text);
                    dialog.screen = Screen::Fields;
                }
                self.keyboard_focus = None;
            }
            CatalogAction::TextCancel => {
                dialog.screen = Screen::Fields;
                self.keyboard_focus = None;
            }
            CatalogAction::TextFocus => {
                if let Screen::Text { focus, .. } = &mut dialog.screen {
                    *focus = 0;
                }
            }
        }
        Ok(())
    }

    pub(super) fn catalog_saved(&mut self, result: &serde_json::Value) {
        let Some(dialog) = self.catalog.take() else {
            return;
        };
        let removed = dialog.mode == Mode::Remove;
        self.status = if removed {
            "Custom definition retired; historical bindings preserved".into()
        } else {
            format!(
                "Saved custom definition {}",
                result["name"].as_str().unwrap_or("")
            )
        };
        self.detail = if removed {
            None
        } else {
            serde_json::from_value(result.clone())
                .ok()
                .map(Record::Definition)
        };
        self.detail_focus = self.detail.is_some();
        self.detail_reader.start();
        self.error = None;
        if let Some(directory) = self.directories.get_mut(&dialog.collection) {
            directory.first();
        }
        self.refresh(false);
    }

    pub(super) fn catalog_move(&mut self, delta: isize) {
        self.keyboard_focus = None;
        if let Some(dialog) = &mut self.catalog {
            let template_count = dialog.template_rows().len();
            let field_count = dialog.fields().len();
            let choices_count = if let Screen::Choices { index, .. } = dialog.screen {
                dialog.choices(index).len()
            } else {
                0
            };
            match &mut dialog.screen {
                Screen::Fields => {
                    dialog.selected = dialog
                        .selected
                        .saturating_add_signed(delta)
                        .min(field_count.saturating_sub(1))
                }
                Screen::Review => dialog
                    .reader
                    .scroll(delta, self.detail_area.height.saturating_sub(2).into()),
                Screen::Templates { selected } => {
                    *selected = selected
                        .saturating_add_signed(delta)
                        .min(template_count.saturating_sub(1))
                }
                Screen::Choices { selected, .. } => {
                    *selected = selected
                        .saturating_add_signed(delta)
                        .min(choices_count.saturating_sub(1))
                }
                Screen::Text { buffer, .. } => {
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
        }
        self.dirty = true;
    }

    pub(super) fn catalog_click(&mut self, position: Position) {
        if let Some(dialog) = &mut self.catalog
            && let Screen::Text { buffer, focus, .. } = &mut dialog.screen
        {
            *focus = 0;
            buffer.click(
                usize::from(position.x.saturating_sub(self.detail_area.x)),
                usize::from(position.y.saturating_sub(self.detail_area.y)),
                self.detail_area.width.into(),
            );
        }
    }

    pub(super) fn catalog_key(&mut self, key: KeyEvent) {
        if let Some(dialog) = &mut self.catalog
            && let Screen::Text { buffer, focus, .. } = &mut dialog.screen
        {
            match key.code {
                KeyCode::Esc => self.action(Action::Catalog(CatalogAction::TextCancel)),
                KeyCode::F(2) => self.action(Action::Catalog(CatalogAction::TextSave)),
                KeyCode::Char('s') if key.modifiers.contains(KeyModifiers::CONTROL) => {
                    self.action(Action::Catalog(CatalogAction::TextSave))
                }
                KeyCode::Tab => *focus = (*focus + 1) % 3,
                KeyCode::BackTab => *focus = (*focus + 2) % 3,
                KeyCode::Enter if *focus > 0 => {
                    let action = if *focus == 1 {
                        CatalogAction::TextSave
                    } else {
                        CatalogAction::TextCancel
                    };
                    self.action(Action::Catalog(action));
                }
                _ if *focus == 0 => buffer.key(key),
                KeyCode::Char('q') => self.action(Action::Quit),
                _ => {}
            }
            self.dirty = true;
            return;
        }
        match key.code {
            KeyCode::Tab | KeyCode::BackTab => self.focus_control(key.code == KeyCode::BackTab),
            KeyCode::Esc => self.action(Action::Back),
            KeyCode::Char('q') => self.action(Action::Quit),
            KeyCode::Char('r') => self.action(Action::Catalog(if self.command.locked() {
                CatalogAction::Retry
            } else {
                CatalogAction::Refresh
            })),
            KeyCode::Up | KeyCode::Char('k') => self.catalog_move(-1),
            KeyCode::Down | KeyCode::Char('j') => self.catalog_move(1),
            KeyCode::PageUp => self.catalog_move(-10),
            KeyCode::PageDown => self.catalog_move(10),
            KeyCode::Home | KeyCode::End => {
                self.keyboard_focus = None;
                let end = key.code == KeyCode::End;
                if let Some(dialog) = &mut self.catalog {
                    let field_last = dialog.fields().len().saturating_sub(1);
                    let template_last = dialog.template_rows().len().saturating_sub(1);
                    let choice_last = if let Screen::Choices { index, .. } = dialog.screen {
                        dialog.choices(index).len().saturating_sub(1)
                    } else {
                        0
                    };
                    match &mut dialog.screen {
                        Screen::Fields => dialog.selected = if end { field_last } else { 0 },
                        Screen::Templates { selected } => {
                            *selected = if end { template_last } else { 0 }
                        }
                        Screen::Choices { selected, .. } => {
                            *selected = if end { choice_last } else { 0 }
                        }
                        Screen::Review if end => dialog
                            .reader
                            .end(self.detail_area.height.saturating_sub(2).into()),
                        Screen::Review => dialog.reader.start(),
                        Screen::Text { .. } => {} // The editor handles its own keys above.
                    }
                }
                self.dirty = true;
            }
            KeyCode::Enter | KeyCode::Char(' ') => {
                let action = self.keyboard_focus.clone().or_else(|| {
                    let dialog = self.catalog.as_ref()?;
                    Some(Action::Catalog(match &dialog.screen {
                        Screen::Fields => CatalogAction::Field(dialog.selected),
                        Screen::Templates { selected } => CatalogAction::ToggleTemplate(
                            dialog.template_rows().get(*selected)?.0.clone(),
                        ),
                        Screen::Choices { index, selected } => CatalogAction::Choose(
                            *index,
                            dialog.choices(*index).get(*selected)?.clone(),
                        ),
                        _ => return None,
                    }))
                });
                if let Some(action) = action {
                    self.action(action);
                }
            }
            _ => {}
        }
    }
}
