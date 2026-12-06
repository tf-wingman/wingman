use super::*;
use crate::config::{Action as ConfigAction, Screen, display};
use ratatui::text::Line;
use ratatui::widgets::Wrap;

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(4),
        Constraint::Length(3),
        Constraint::Min(1),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(area);
    let state = &app.configuration;
    let target = state
        .target
        .as_ref()
        .map(reference)
        .unwrap_or("Not selected");
    let id = state
        .target
        .as_ref()
        .map(|target| target.id.as_str())
        .unwrap_or("Unknown");
    let observed = state
        .version
        .as_ref()
        .map(|version| {
            format!(
                "Revision {} · observed {}",
                version.data.revision, version.data.observed_at
            )
        })
        .unwrap_or_else(|| "Config has not been observed".into());
    let health = state
        .node
        .as_ref()
        .map(|node| {
            format!(
                "{} · last seen {}",
                node.reachability,
                node.observed_at.as_deref().unwrap_or("Never seen")
            )
        })
        .unwrap_or_else(|| "Node observation unavailable".into());
    let drift = state
        .version
        .as_ref()
        .map(|version| {
            let drift = &version.data.drift;
            format!(
                "Handle mappings {} · {} unknown nodes",
                if drift["different"].as_bool() == Some(true) {
                    "differ"
                } else {
                    "agree among observed nodes"
                },
                drift["unknown_nodes"].as_array().map_or(0, Vec::len)
            )
        })
        .unwrap_or_default();
    let heading = format!("Config · {target}\n{id}\n{observed} · {health}\n{drift}");
    frame.render_widget(
        Paragraph::new(wingman_terminal::text::inert(&heading)).style(palette.base()),
        rows[0],
    );
    let error = [
        app.error.as_deref(),
        app.command.error.as_deref(),
        state.error.as_deref(),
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
    match &state.screen {
        Screen::Settings => settings(frame, app, rows[2], palette),
        Screen::Review => {
            let text = if error.is_empty() {
                state.review()
            } else {
                format!("{error}\n\n{}", state.review())
            };
            reader(
                frame,
                &mut app.configuration.reader,
                &text,
                rows[2],
                "Review target and changed keys · j/k scroll",
                palette,
            );
        }
        Screen::Drift => {
            let text = drift_text(state);
            reader(
                frame,
                &mut app.configuration.reader,
                &text,
                rows[2],
                "Commander handle observations · j/k scroll",
                palette,
            );
        }
        Screen::Targets => targets(frame, app, rows[2], palette),
        Screen::Choices { .. } => choices(frame, app, rows[2], palette),
        Screen::Object { .. } => {
            // This is a field editor, so its controls own input until closed.
            app.hits.clear();
            if let Screen::Object { buffer, focus, .. } = &mut app.configuration.screen {
                buffer.draw(frame, rows[2], palette, *focus == 0);
            }
            app.hits.push(HitTarget {
                area: rows[2],
                action: Action::Configuration(ConfigAction::ObjectFocus),
            });
        }
    }
    let state = &app.configuration;
    let hint = if state.loading {
        "Reading the selected node… last observed values retained".into()
    } else if !state.status.is_empty() && matches!(state.screen, Screen::Settings) {
        state.status.clone()
    } else {
        match state.screen {
            Screen::Settings => format!(
                "{} changed keys · Enter/e edit · t target · v review",
                state.draft.len()
            ),
            Screen::Targets => "Choose the exact target node · pages are bounded".into(),
            Screen::Choices { ref key, .. } => format!("Choose {key}"),
            Screen::Review => "Only the displayed target and changed keys will be written".into(),
            Screen::Object { .. } => {
                "JSON object · Enter new line · Ctrl-S/F2 keep · Tab actions · Esc cancel".into()
            }
            Screen::Drift => {
                "Unknown nodes remain unknown; observations include their timestamps".into()
            }
        }
    };
    frame.render_widget(
        Paragraph::new(cell(&hint, rows[3].width.into())).style(palette.base().fg(palette.muted)),
        rows[3],
    );
    let controls = if app.command.busy && state.saving {
        vec![]
    } else if state.saving {
        vec![(
            "[Retry same command]",
            Action::Configuration(ConfigAction::Retry),
        )]
    } else if state.awaiting_readback() {
        vec![(
            "[r Refresh readback]",
            Action::Configuration(ConfigAction::Refresh),
        )]
    } else {
        match state.screen {
            Screen::Settings => vec![
                (
                    "[t Target node]",
                    Action::Configuration(ConfigAction::Targets),
                ),
                ("[r Refresh]", Action::Configuration(ConfigAction::Refresh)),
                ("[v Review]", Action::Configuration(ConfigAction::Review)),
                ("[Discard]", Action::Configuration(ConfigAction::Discard)),
                ("[g Drift]", Action::Configuration(ConfigAction::Drift)),
            ],
            Screen::Review => vec![
                ("[Back]", Action::Configuration(ConfigAction::Back)),
                ("[r Refresh]", Action::Configuration(ConfigAction::Refresh)),
                ("[a Apply]", Action::Configuration(ConfigAction::Apply)),
            ],
            Screen::Drift | Screen::Choices { .. } => {
                vec![("[Back]", Action::Configuration(ConfigAction::Back))]
            }
            Screen::Object { .. } => vec![
                (
                    "[Keep value]",
                    Action::Configuration(ConfigAction::ObjectSave),
                ),
                (
                    "[Cancel field]",
                    Action::Configuration(ConfigAction::ObjectCancel),
                ),
            ],
            Screen::Targets => {
                let directory = &app.directories[&crate::directory::Collection::Nodes];
                let mut controls = vec![
                    ("[Back]", Action::Configuration(ConfigAction::Back)),
                    ("[r Refresh]", Action::Configuration(ConfigAction::Refresh)),
                ];
                if directory.has_previous() {
                    controls.push((
                        "[Previous]",
                        Action::Configuration(ConfigAction::PreviousTargets),
                    ));
                    controls.push(("[First]", Action::Configuration(ConfigAction::FirstTargets)));
                }
                if directory
                    .page
                    .as_ref()
                    .is_some_and(|page| page.next_cursor.is_some())
                {
                    controls.push(("[Next]", Action::Configuration(ConfigAction::NextTargets)));
                }
                controls
            }
        }
    };
    if app.command.busy && state.saving {
        frame.render_widget(
            Paragraph::new("Config command in progress…").style(palette.base()),
            rows[4],
        );
    } else {
        toolbar(frame, app, rows[4], controls, palette);
    }
    if let Screen::Object { focus, .. } = app.configuration.screen
        && focus > 0
    {
        let action = Action::Configuration(if focus == 1 {
            ConfigAction::ObjectSave
        } else {
            ConfigAction::ObjectCancel
        });
        if let Some(hit) = app.hits.iter().find(|hit| hit.action == action) {
            frame.buffer_mut().set_style(hit.area, palette.selected());
        }
    }
}

fn settings(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let state = &app.configuration;
    let Some(version) = &state.version else {
        frame.render_widget(
            Paragraph::new(if state.loading {
                "Loading Config…"
            } else {
                "No Config observed for this node · r retry or t choose node"
            })
            .style(palette.base()),
            area,
        );
        return;
    };
    let mut selected = ListState::default().with_selected(Some(state.selected));
    let items = version
        .data
        .settings
        .iter()
        .map(|setting| {
            let value = if setting.kind == "secret" || setting.configured.is_some() {
                if setting.configured == Some(true) {
                    "Configured".into()
                } else {
                    "Unset".into()
                }
            } else {
                format!(
                    "Effective: {}{}{}",
                    display(&setting.effective),
                    if setting.pending.is_null() {
                        String::new()
                    } else {
                        format!(" · Pending: {}", display(&setting.pending))
                    },
                    state
                        .draft
                        .get(&setting.key)
                        .map(|draft| format!(" · Draft: {}", display(draft)))
                        .unwrap_or_default()
                )
            };
            ListItem::new(vec![
                Line::raw(cell(
                    &format!(
                        "{}{}{}{}",
                        setting.label,
                        setting
                            .unit
                            .as_ref()
                            .map(|unit| format!(" ({unit})"))
                            .unwrap_or_default(),
                        if !setting.mutable || setting.kind == "secret" {
                            " · read-only"
                        } else {
                            ""
                        },
                        if setting.restart_required {
                            " · restart required"
                        } else {
                            ""
                        }
                    ),
                    area.width.saturating_sub(2).into(),
                )),
                Line::raw(cell(
                    &format!("  {value}"),
                    area.width.saturating_sub(2).into(),
                )),
            ])
        })
        .collect::<Vec<_>>();
    frame.render_stateful_widget(
        List::new(items)
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› "),
        area,
        &mut selected,
    );
    let mut y = area.y;
    for setting in version.data.settings.iter().skip(selected.offset()) {
        if y + 1 >= area.bottom() {
            break;
        }
        if setting.mutable
            && setting.kind != "secret"
            && !state.saving
            && !state.awaiting_readback()
        {
            app.hits.push(HitTarget {
                area: Rect::new(area.x, y, area.width, 2),
                action: Action::Configuration(ConfigAction::Edit(setting.key.clone())),
            });
        }
        y += 2;
    }
}

fn targets(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let directory = &app.directories[&crate::directory::Collection::Nodes];
    let rows = directory
        .page
        .as_ref()
        .map(|page| {
            page.items
                .iter()
                .filter_map(|record| {
                    if let Record::Node(node) = record {
                        Some((
                            node.id.clone(),
                            format!("{} · {} · {}", node.name(), node.role, node.reachability),
                        ))
                    } else {
                        None
                    }
                })
                .collect::<Vec<_>>()
        })
        .unwrap_or_default();
    if rows.is_empty() {
        frame.render_widget(
            Paragraph::new(directory.error.as_deref().unwrap_or(if directory.loading {
                "Loading nodes…"
            } else {
                "No nodes observed"
            }))
            .wrap(Wrap { trim: false })
            .style(palette.base()),
            area,
        );
        return;
    }
    let mut state = ListState::default().with_selected(Some(directory.selected));
    frame.render_stateful_widget(
        List::new(
            rows.iter()
                .map(|(_, label)| ListItem::new(cell(label, area.width.saturating_sub(2).into()))),
        )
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
            action: Action::Configuration(ConfigAction::SelectTarget(id.clone())),
        });
    }
}

fn choices(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let Screen::Choices { ref key, selected } = app.configuration.screen else {
        return;
    };
    let values = app
        .configuration
        .setting_key(key)
        .map(|setting| {
            if setting.kind == "boolean" {
                vec!["true".into(), "false".into()]
            } else {
                setting.choices.clone().unwrap_or_default()
            }
        })
        .unwrap_or_default();
    let mut state = ListState::default().with_selected(Some(selected));
    frame.render_stateful_widget(
        List::new(
            values
                .iter()
                .map(|value| ListItem::new(cell(value, area.width.saturating_sub(2).into()))),
        )
        .style(palette.base())
        .highlight_style(palette.selected())
        .highlight_symbol("› "),
        area,
        &mut state,
    );
    for (index, value) in values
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
            action: Action::Configuration(ConfigAction::Choose(key.clone(), value.clone())),
        });
    }
}

fn drift_text(state: &crate::config::State) -> String {
    let Some(version) = &state.version else {
        return "No mapping observations available.".into();
    };
    let drift = &version.data.drift;
    let mut text = if drift["different"].as_bool() == Some(true) {
        "Mappings differ between observed nodes.\n".to_owned()
    } else {
        "Observed mappings agree.\n".to_owned()
    };
    for row in drift["observed_nodes"].as_array().into_iter().flatten() {
        text.push_str(&format!(
            "\n{} · observed {}\n{}\n",
            row["node"]["label"]
                .as_str()
                .or(row["node"]["id"].as_str())
                .unwrap_or("Unknown node"),
            row["observed_at"].as_str().unwrap_or("Unknown"),
            display(&row["handles"])
        ));
    }
    for row in drift["unknown_nodes"].as_array().into_iter().flatten() {
        text.push_str(&format!(
            "\n{} · Unknown: {}\n",
            row["node"]["label"]
                .as_str()
                .or(row["node"]["id"].as_str())
                .unwrap_or("Unknown node"),
            row["reason"].as_str().unwrap_or("Not observed")
        ));
    }
    text
}
