use super::*;
use crate::catalog::{Action as CatalogAction, Kind, Mode, Screen};
use ratatui::text::Line;
use ratatui::widgets::Wrap;

pub(super) fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.hits.clear();
    let area = centered(frame.area(), 108, 34);
    frame.render_widget(Clear, area);
    let dialog = app.catalog.as_ref().unwrap();
    let title = format!("{:?} {}", dialog.mode, dialog.collection.label());
    let block = Block::bordered().title(title).style(palette.base());
    let inner = block.inner(area);
    frame.render_widget(block, area);
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Length(3),
        Constraint::Min(1),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(inner);
    let heading = dialog
        .current
        .as_ref()
        .map(|current| {
            format!(
                "{} · {} · revision {} · {} live\n{}",
                current.data.name,
                current.data.origin,
                current.data.revision,
                current.data.live_usage,
                current.data.id
            )
        })
        .unwrap_or_else(|| {
            if dialog.mode == Mode::Add {
                "New custom definition · creates no agent".into()
            } else {
                "Loading current source definition…".into()
            }
        });
    frame.render_widget(
        Paragraph::new(heading).style(palette.base().fg(palette.muted)),
        rows[0],
    );
    let error = [
        app.error.as_deref(),
        app.command.error.as_deref(),
        dialog.error.as_deref(),
    ]
    .into_iter()
    .flatten()
    .collect::<Vec<_>>()
    .join("\n");
    frame.render_widget(
        Paragraph::new(wingman_terminal::text::inert(&error))
            .wrap(Wrap { trim: false })
            .style(palette.base().fg(palette.bad)),
        rows[1],
    );
    app.detail_area = rows[2];
    match &dialog.screen {
        Screen::Fields => fields(frame, app, rows[2], palette),
        Screen::Review => {
            let text = if error.is_empty() {
                dialog.review()
            } else {
                format!("{error}\n\n{}", dialog.review())
            };
            reader(
                frame,
                &mut app.catalog.as_mut().unwrap().reader,
                &text,
                rows[2],
                "Review · j/k scroll",
                palette,
            );
        }
        Screen::Templates { .. } => templates(frame, app, rows[2], palette),
        Screen::Choices { .. } => choices(frame, app, rows[2], palette),
        Screen::Text { .. } => {
            let dialog = app.catalog.as_mut().unwrap();
            if let Screen::Text { buffer, focus, .. } = &mut dialog.screen {
                buffer.draw(frame, rows[2], palette, *focus == 0);
                app.hits.push(HitTarget {
                    area: rows[2],
                    action: Action::Catalog(CatalogAction::TextFocus),
                });
            }
        }
    }
    let dialog = app.catalog.as_ref().unwrap();
    let hint = if dialog.loading {
        "Refreshing current revision and choices…".to_owned()
    } else {
        match dialog.screen {
            Screen::Fields => {
                "Enter/click edits a field · Tab focuses controls · Esc reviews departure".into()
            }
            Screen::Review => {
                "Review exact target and changes · existing bindings retain their revisions".into()
            }
            Screen::Templates { .. } => format!(
                "{} selected · Space/Enter/click toggles · choices are paged",
                dialog.selected_templates().len()
            ),
            Screen::Choices { index, .. } => format!(
                "{} · current: {}",
                dialog.fields()[index].label,
                dialog.value(index)
            ),
            Screen::Text { index, .. } => format!(
                "{} · Enter new line · Ctrl-S/F2 keep value · Tab actions · Esc cancel",
                dialog.fields()[index].label
            ),
        }
    };
    frame.render_widget(
        Paragraph::new(cell(&hint, rows[3].width.into())).style(palette.base().fg(palette.muted)),
        rows[3],
    );
    if app.command.busy {
        app.hits.clear();
        frame.render_widget(
            Paragraph::new("Command in progress…").style(palette.base()),
            rows[4],
        );
        return;
    }
    if app.command.locked() {
        app.hits.clear();
        toolbar(
            frame,
            app,
            rows[4],
            vec![(
                "[Retry same command]",
                Action::Catalog(CatalogAction::Retry),
            )],
            palette,
        );
        return;
    }
    let dialog = app.catalog.as_ref().unwrap();
    let controls = match dialog.screen {
        Screen::Fields => vec![
            ("[Cancel]", Action::Catalog(CatalogAction::Cancel)),
            ("[r Refresh]", Action::Catalog(CatalogAction::Refresh)),
            ("[Review changes]", Action::Catalog(CatalogAction::Review)),
        ],
        Screen::Review => {
            let mut controls = vec![
                (
                    if dialog.mode == Mode::Remove {
                        "[Cancel]"
                    } else {
                        "[Back to fields]"
                    },
                    Action::Catalog(CatalogAction::Back),
                ),
                ("[r Refresh]", Action::Catalog(CatalogAction::Refresh)),
            ];
            let removable = dialog.current.as_ref().is_some_and(|current| {
                current.data.origin == "custom"
                    && current.data.retired_at.is_none()
                    && current.data.live_usage == 0
            });
            if !dialog.loading
                && dialog.error.is_none()
                && dialog.initialized
                && (dialog.mode != Mode::Remove || removable)
            {
                controls.push((
                    if dialog.mode == Mode::Remove {
                        "[Remove definition]"
                    } else {
                        "[Save definition]"
                    },
                    Action::Catalog(CatalogAction::Save),
                ));
            }
            controls
        }
        Screen::Templates { .. } => {
            let mut controls = vec![("[Back to fields]", Action::Catalog(CatalogAction::Back))];
            if dialog
                .templates
                .as_ref()
                .is_some_and(|page| page.next_cursor.is_some())
            {
                controls.push((
                    "[More templates]",
                    Action::Catalog(CatalogAction::NextTemplates),
                ));
            }
            controls.push((
                "[First templates]",
                Action::Catalog(CatalogAction::FirstTemplates),
            ));
            controls
        }
        Screen::Choices { index, .. } => {
            let mut controls = vec![("[Back to fields]", Action::Catalog(CatalogAction::Back))];
            if dialog.fields()[index].key != "base_group" {
                controls.push((
                    "[Enter value]",
                    Action::Catalog(CatalogAction::Custom(index)),
                ));
                if dialog
                    .harnesses
                    .as_ref()
                    .is_some_and(|page| page.next_cursor.is_some())
                {
                    controls.push((
                        "[More suggestions]",
                        Action::Catalog(CatalogAction::MoreSuggestions),
                    ));
                }
            }
            controls
        }
        Screen::Text { .. } => vec![
            ("[Keep value]", Action::Catalog(CatalogAction::TextSave)),
            ("[Cancel field]", Action::Catalog(CatalogAction::TextCancel)),
        ],
    };
    toolbar(frame, app, rows[4], controls, palette);
    if let Some(dialog) = &app.catalog
        && let Screen::Text { focus, .. } = dialog.screen
        && focus > 0
    {
        let action = Action::Catalog(if focus == 1 {
            CatalogAction::TextSave
        } else {
            CatalogAction::TextCancel
        });
        if let Some(hit) = app.hits.iter().find(|hit| hit.action == action) {
            frame.buffer_mut().set_style(hit.area, palette.selected());
        }
    }
}

fn fields(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let dialog = app.catalog.as_ref().unwrap();
    let items = dialog
        .fields()
        .iter()
        .enumerate()
        .map(|(index, field)| {
            let value = if field.kind == Kind::Templates {
                format!("{} templates selected", dialog.selected_templates().len())
            } else {
                let value = dialog.value(index);
                format!(
                    "{}{}",
                    value.lines().next().unwrap_or(""),
                    if value.contains('\n') {
                        " · multiline"
                    } else {
                        ""
                    }
                )
            };
            ListItem::new(vec![
                Line::raw(cell(field.label, area.width.saturating_sub(4).into())),
                Line::raw(cell(
                    &format!("  {value}"),
                    area.width.saturating_sub(4).into(),
                )),
            ])
        })
        .collect::<Vec<_>>();
    let mut state = ListState::default().with_selected(Some(dialog.selected));
    frame.render_stateful_widget(
        List::new(items)
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› "),
        area,
        &mut state,
    );
    let mut y = area.y;
    for index in state.offset()..dialog.fields().len() {
        if y + 1 >= area.bottom() {
            break;
        }
        app.hits.push(HitTarget {
            area: Rect::new(area.x, y, area.width, 2),
            action: Action::Catalog(CatalogAction::Field(index)),
        });
        y += 2;
    }
}

fn templates(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let dialog = app.catalog.as_ref().unwrap();
    let selected_ids = dialog.selected_templates();
    let rows = dialog.template_rows();
    let selected = match dialog.screen {
        Screen::Templates { selected } => selected,
        _ => 0,
    };
    let mut state = ListState::default().with_selected(Some(selected));
    frame.render_stateful_widget(
        List::new(rows.iter().map(|(id, label)| {
            ListItem::new(cell(
                &format!(
                    "[{}] {} · {}",
                    if selected_ids.contains(id) { "x" } else { " " },
                    label,
                    id
                ),
                area.width.saturating_sub(2).into(),
            ))
        }))
        .style(palette.base())
        .highlight_style(palette.selected())
        .highlight_symbol("› "),
        area,
        &mut state,
    );
    for (index, (id, _)) in rows
        .iter()
        .enumerate()
        .skip(state.offset())
        .take(area.height.into())
    {
        app.hits.push(HitTarget {
            area: Rect::new(
                area.x,
                area.y + (index - state.offset()) as u16,
                area.width,
                1,
            ),
            action: Action::Catalog(CatalogAction::ToggleTemplate(id.clone())),
        });
    }
}

fn choices(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let dialog = app.catalog.as_ref().unwrap();
    let Screen::Choices { index, selected } = dialog.screen else {
        return;
    };
    let choices = dialog.choices(index);
    if choices.is_empty() {
        frame.render_widget(
            Paragraph::new(
                "No observed suggestions on this page. Enter a value or load more suggestions.",
            )
            .wrap(Wrap { trim: false })
            .style(palette.base()),
            area,
        );
        return;
    }
    let mut state = ListState::default().with_selected(Some(selected));
    frame.render_stateful_widget(
        List::new(
            choices
                .iter()
                .map(|value| ListItem::new(cell(value, area.width.saturating_sub(2).into()))),
        )
        .style(palette.base())
        .highlight_style(palette.selected())
        .highlight_symbol("› "),
        area,
        &mut state,
    );
    for (row, value) in choices
        .iter()
        .enumerate()
        .skip(state.offset())
        .take(area.height.into())
    {
        app.hits.push(HitTarget {
            area: Rect::new(
                area.x,
                area.y + (row - state.offset()) as u16,
                area.width,
                1,
            ),
            action: Action::Catalog(CatalogAction::Choose(index, value.clone())),
        });
    }
}
