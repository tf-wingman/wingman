//! Terminal presentation; all remote strings pass through inert rendering.

use crate::app::{Action, App};
use ratatui::Frame;
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::widgets::{Block, Borders, Clear, List, ListItem, ListState, Paragraph, Wrap};
use wingman_terminal::shell::{HitTarget, Shell};
use wingman_terminal::text::{cell, inert, padded};
use wingman_terminal::theme::Palette;

pub const NAVIGATION: [&str; 4] = ["Files", "Config", "Commander", "Connection"];
pub const COMMANDS: [(&str, Action); 12] = [
    ("Files", Action::Navigate(0)),
    ("Config", Action::Navigate(1)),
    ("Commander", Action::Navigate(2)),
    ("Connection", Action::Navigate(3)),
    ("Filters", Action::Filter),
    ("Refresh / reconnect", Action::Refresh),
    ("Download selected original", Action::Download),
    ("Cancel active download", Action::CancelTransfer),
    ("Edit remote preview cap", Action::ConfigEdit),
    ("Retry pending Config command", Action::ConfigApply),
    ("Help", Action::Help),
    ("Quit", Action::Quit),
];

pub fn button(
    frame: &mut Frame,
    app: &mut App,
    area: Rect,
    text: &str,
    action: Action,
    palette: Palette,
) {
    frame.render_widget(
        Paragraph::new(cell(text, area.width.into())).style(palette.base().fg(palette.accent)),
        area,
    );
    app.hits.push(HitTarget { area, action });
}

pub fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.hits.clear();
    app.list_area = Rect::default();
    app.detail_area = Rect::default();
    let deployment = app
        .meta
        .as_ref()
        .map(|meta| {
            meta.deployment
                .label
                .as_deref()
                .unwrap_or(&meta.deployment.id)
        })
        .unwrap_or("Disconnected")
        .to_owned();
    let status = app
        .transfer
        .as_ref()
        .map(|transfer| {
            format!(
                "Download {} / {} bytes",
                transfer.progress.received, transfer.progress.total
            )
        })
        .unwrap_or_else(|| app.error.as_deref().unwrap_or(&app.status).to_owned());
    let shell = Shell {
        title: "File Store",
        deployment: &deployment,
        navigation: &NAVIGATION,
        selected: app.section,
        navigation_open: app.navigation,
        status: &status,
    };
    let areas = shell.draw(frame, palette);
    app.hits.push(HitTarget {
        area: areas.menu,
        action: Action::Menu,
    });
    let footer = Layout::horizontal([
        Constraint::Min(0),
        Constraint::Length(if app.transfer.is_some() { 10 } else { 0 }),
        Constraint::Length(9),
    ])
    .split(areas.footer);
    frame.render_widget(Clear, areas.footer);
    frame.render_widget(
        Paragraph::new(cell(&status, footer[0].width.into()))
            .style(palette.base().fg(palette.muted)),
        footer[0],
    );
    if app.transfer.is_some() {
        button(
            frame,
            app,
            footer[1],
            "[x Cancel]",
            Action::CancelTransfer,
            palette,
        );
    }
    button(frame, app, footer[2], "[Actions]", Action::Palette, palette);
    match app.section {
        0 => files(frame, app, areas.body, palette),
        1 => configuration(frame, app, areas.body, palette),
        2 => commander(frame, app, areas.body, palette),
        3 => frame.render_widget(Paragraph::new(format!("Connection\n\nProfile: {}\nEndpoint: {}\nCA: {}\nTheme: {}\n\nPress e to edit, s to save, r to retry. Press m for navigation.", inert(&app.profile_name), inert(app.settings.url.as_deref().unwrap_or("Not set")), inert(&app.settings.ca_file.as_ref().map(|p| p.display().to_string()).unwrap_or_else(|| "Host trust".into())), app.settings.theme)).style(palette.base()).wrap(Wrap { trim: false }), areas.body),
        _ => frame.render_widget(Paragraph::new("Unknown section. Open Menu to return to Files.").style(palette.base()), areas.body),
    }
    if app.section == 3 {
        let y = areas.body.y + areas.body.height.saturating_sub(2);
        button(
            frame,
            app,
            Rect::new(areas.body.x, y, 24.min(areas.body.width), 1),
            "[e Edit connection]",
            Action::Connection,
            palette,
        );
        button(
            frame,
            app,
            Rect::new(areas.body.x, y + 1, 24.min(areas.body.width), 1),
            "[s Save local profile]",
            Action::SaveConnection,
            palette,
        );
    }
    // A drawer covers the catalog. Only the drawer's stable targets remain active.
    if app.navigation {
        if frame.area().width < 120 {
            app.hits.retain(|hit| hit.action == Action::Menu);
        }
        shell.draw_navigation(frame, areas.navigation, palette);
        for index in 0..4 {
            if index < usize::from(areas.navigation.height) {
                app.hits.push(HitTarget {
                    area: Rect::new(
                        areas.navigation.x,
                        areas.navigation.y + index as u16,
                        areas.navigation.width,
                        1,
                    ),
                    action: Action::Navigate(index),
                });
            }
        }
    }
    if app.help {
        app.hits.clear();
        let area = centered(frame.area(), 76, 24);
        frame.render_widget(Clear, area);
        frame.render_widget(Paragraph::new("j/k or arrows  Move selection / scroll details\nEnter          Open file\nTab/Shift-Tab  Cycle controls; Enter activates\nLeft/Right     Focus list / inspector\n/              Filters and sort\nCtrl-P         Action palette\nd              Download selected original\na/n/b          Choose name / more names / first names\nPage Up/Down   Previous / next page\nHome/End       First / last row\nr              Refresh / reconnect\nm              Navigation\nEsc            Close details / help\nq or Ctrl-C    Quit\nCtrl-Z         Suspend and restore terminal\n\nMouse: click a row; wheel scrolls.\n? or Esc closes help.").block(Block::bordered().title("Help")).style(palette.base()).wrap(Wrap { trim: false }), area);
        button(
            frame,
            app,
            Rect::new(
                area.x + 1,
                area.y + area.height.saturating_sub(2),
                area.width.saturating_sub(2),
                1,
            ),
            "[Close]",
            Action::Help,
            palette,
        );
    }
    if let Some(index) = app.action_palette {
        app.hits.clear();
        let area = centered(frame.area(), 52, 15);
        frame.render_widget(Clear, area);
        let items = COMMANDS.iter().map(|(label, _)| ListItem::new(*label));
        let list = List::new(items)
            .block(Block::bordered().title("Actions · Enter / Esc"))
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› ");
        frame.render_stateful_widget(
            list,
            area,
            &mut ListState::default().with_selected(Some(index)),
        );
        for (index, (_, action)) in COMMANDS
            .iter()
            .enumerate()
            .take(area.height.saturating_sub(2) as usize)
        {
            app.hits.push(HitTarget {
                area: Rect::new(
                    area.x + 1,
                    area.y + 1 + index as u16,
                    area.width.saturating_sub(2),
                    1,
                ),
                action: action.clone(),
            });
        }
    }
    if let Some(form) = &app.form {
        let area = centered(frame.area(), 78, (form.fields.len() as u16 * 2 + 5).min(23));
        app.hits = form
            .draw(frame, area, palette)
            .into_iter()
            .map(|hit| HitTarget {
                area: hit.area,
                action: Action::Edit(hit.action),
            })
            .collect();
    }
    if let Some(action) = &app.keyboard_focus
        && let Some(hit) = app.hits.iter().find(|hit| hit.action == *action)
    {
        frame.buffer_mut().set_style(hit.area, palette.selected());
    }
}

fn files(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let toolbar = Layout::horizontal([
        Constraint::Length(15),
        Constraint::Length(15),
        Constraint::Min(0),
    ])
    .split(rows[0]);
    button(
        frame,
        app,
        toolbar[0],
        "[r Refresh]",
        Action::Refresh,
        palette,
    );
    button(
        frame,
        app,
        toolbar[1],
        "[/ Filters]",
        Action::Filter,
        palette,
    );
    frame.render_widget(
        Paragraph::new(if app.loading {
            "Loading…"
        } else {
            "Read-only immutable files"
        })
        .style(palette.base().fg(palette.muted)),
        toolbar[2],
    );
    let side_by_side = frame.area().width >= 120 && app.inspector;
    let panes = Layout::horizontal([
        Constraint::Percentage(if side_by_side { 52 } else { 100 }),
        Constraint::Min(0),
    ])
    .split(rows[1]);
    if !app.inspector || side_by_side {
        app.list_area = panes[0];
        let height = panes[0].height.saturating_sub(2) as usize;
        let start = app.selected.saturating_sub(height.saturating_sub(1));
        let mut hits = vec![];
        let items: Vec<_> = app
            .files
            .as_ref()
            .map(|page| {
                page.items
                    .iter()
                    .enumerate()
                    .skip(start)
                    .take(height)
                    .map(|(index, file)| {
                        hits.push(HitTarget {
                            area: Rect::new(
                                panes[0].x + 1,
                                panes[0].y + 1 + (index - start) as u16,
                                panes[0].width.saturating_sub(2),
                                1,
                            ),
                            action: Action::Select(file.hash.clone()),
                        });
                        let name_width = panes[0].width.saturating_sub(27) as usize;
                        ListItem::new(format!(
                            "{} {:>10} {}",
                            padded(&file.display_name, name_width),
                            file.bytes,
                            if file.available() {
                                "[ready]"
                            } else {
                                "[missing]"
                            }
                        ))
                    })
                    .collect()
            })
            .unwrap_or_default();
        let label = if app.files.as_ref().is_some_and(|page| page.items.is_empty()) {
            "Files — no matches"
        } else {
            "Files — filename / bytes / availability"
        };
        let list = List::new(items)
            .block(
                Block::new()
                    .borders(Borders::ALL)
                    .title(label)
                    .border_style(palette.base().fg(if app.detail_focus {
                        palette.border
                    } else {
                        palette.accent
                    })),
            )
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› ");
        let mut state = ListState::default().with_selected(Some(app.selected - start));
        frame.render_stateful_widget(list, panes[0], &mut state);
        app.hits.extend(hits);
    }
    if app.inspector {
        let detail_area = if side_by_side { panes[1] } else { rows[1] };
        app.detail_area = detail_area;
        inspector(frame, app, detail_area, palette);
        if app.current().is_some_and(|file| file.available()) {
            button(
                frame,
                app,
                Rect::new(
                    detail_area.x + 1,
                    detail_area.y,
                    detail_area.width.saturating_sub(2).min(24),
                    1,
                ),
                "[d Download original]",
                Action::Download,
                palette,
            );
        }
        button(
            frame,
            app,
            Rect::new(
                detail_area.x + 25.min(detail_area.width),
                detail_area.y,
                detail_area.width.saturating_sub(25).min(14),
                1,
            ),
            "[Esc Back]",
            Action::Back,
            palette,
        );
    }
    let paging = Layout::horizontal([
        Constraint::Length(20),
        Constraint::Length(20),
        Constraint::Min(0),
    ])
    .split(rows[2]);
    button(
        frame,
        app,
        paging[0],
        "[PgUp Previous]",
        Action::Previous,
        palette,
    );
    button(frame, app, paging[1], "[PgDn Next]", Action::Next, palette);
    button(frame, app, paging[2], "[? Help]", Action::Help, palette);
}

fn inspector(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let Some(file) = app.current() else {
        return;
    };
    let aliases = app
        .aliases
        .as_ref()
        .map(|page| {
            page.items
                .iter()
                .map(|alias| inert(&alias.filename))
                .collect::<Vec<_>>()
                .join("\n")
        })
        .unwrap_or_else(|| {
            if file.alias_count == 0 {
                "No attachment names recorded.".into()
            } else {
                "Loading names…".into()
            }
        });
    let preview = app
        .preview
        .as_ref()
        .map(|preview| {
            if preview.kind == "text" {
                format!(
                    "{}{}",
                    inert(preview.text.as_deref().unwrap_or_default()),
                    if preview.truncated {
                        "\n[Excerpt truncated — download contains full original]"
                    } else {
                        ""
                    }
                )
            } else {
                format!("[{} — {}]", inert(&preview.kind), inert(&preview.state))
            }
        })
        .unwrap_or_else(|| {
            if !file.available() {
                "Original unavailable".into()
            } else if file.media_type == "text/plain" {
                "Loading bounded text…".into()
            } else {
                format!(
                    "[{} — original available for download]",
                    inert(&file.media_type)
                )
            }
        });
    let text = format!(
        "{}\n{}{}\n\nSHA-256\n{}\n\n{} bytes · {}\nStored UTC: {}\n\nNames ({})\n{}\n\nPreview\n{}",
        inert(app.active_alias.as_deref().unwrap_or(&file.display_name)),
        inert(&file.availability),
        if app
            .preview
            .as_ref()
            .is_some_and(|preview| preview.truncated)
        {
            " [text excerpt truncated]"
        } else {
            ""
        },
        inert(&file.hash),
        file.bytes,
        inert(&file.media_type),
        inert(&file.first_stored_at),
        file.alias_count,
        aliases,
        preview
    );
    let web = app
        .meta
        .as_ref()
        .and_then(|meta| meta.public_web_bases.get("file_store"))
        .and_then(Option::as_deref)
        .map(|base| {
            format!(
                "\n\nWeb detail\n{}/files/{}",
                inert(base.trim_end_matches('/')),
                inert(&file.hash)
            )
        })
        .unwrap_or_default();
    let text = text + &web;
    let content_area = Rect::new(area.x, area.y, area.width, area.height.saturating_sub(2));
    let paragraph = Paragraph::new(text)
        .style(palette.base())
        .block(
            Block::bordered()
                .title("File details · Esc Back")
                .border_style(palette.base().fg(if app.detail_focus {
                    palette.accent
                } else {
                    palette.border
                })),
        )
        .wrap(Wrap { trim: false });
    let maximum = paragraph
        .line_count(content_area.width)
        .saturating_sub(usize::from(content_area.height));
    app.detail_scroll = app.detail_scroll.min(maximum.min(u16::MAX as usize) as u16);
    frame.render_widget(paragraph.scroll((app.detail_scroll, 0)), content_area);
    let y = area.y + area.height.saturating_sub(2);
    if let Some(names) = &app.aliases
        && !names.items.is_empty()
    {
        let index = app
            .active_alias
            .as_ref()
            .and_then(|name| names.items.iter().position(|alias| alias.filename == *name))
            .map_or(0, |index| (index + 1) % names.items.len());
        let name = names.items[index].filename.clone();
        button(
            frame,
            app,
            Rect::new(area.x, y, area.width, 1),
            "[a Choose next attachment name]",
            Action::Alias(name),
            palette,
        );
    }
    let widths = Layout::horizontal([Constraint::Percentage(50), Constraint::Percentage(50)])
        .split(Rect::new(area.x, y + 1, area.width, 1));
    button(
        frame,
        app,
        widths[0],
        "[n More names]",
        Action::MoreNames,
        palette,
    );
    button(
        frame,
        app,
        widths[1],
        "[b First names]",
        Action::FirstNames,
        palette,
    );
}

fn configuration(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let mut text = "Remote File Store configuration\n\n".to_owned();
    if let Some(version) = &app.config.version {
        text.push_str(&format!(
            "Revision {} · observed {}\n\n",
            version.data.revision,
            inert(&version.data.observed_at)
        ));
        for setting in &version.data.settings {
            text.push_str(&format!(
                "{}: {}{}{}\n",
                inert(&setting.label),
                setting
                    .configured
                    .map(|configured| if configured {
                        "configured".into()
                    } else {
                        "not configured".into()
                    })
                    .unwrap_or_else(|| inert(&setting.effective.to_string())),
                if setting.mutable { "" } else { " [read-only]" },
                if setting.restart_required {
                    " [restart required]"
                } else {
                    ""
                }
            ));
        }
        for setting in &version.data.settings {
            if setting.key == crate::config::KEY && !setting.pending.is_null() {
                text.push_str(&format!(
                    "Pending preview bytes: {}\n",
                    inert(&setting.pending.to_string())
                ));
            }
        }
        if !version.data.drift.is_null() {
            text.push_str(&format!(
                "\nConfiguration drift: {}\n",
                inert(&version.data.drift.to_string())
            ));
        }
    } else {
        text.push_str("Loading Config… Press r to retry.\n");
    }
    if let Some(draft) = &app.config.draft {
        text.push_str(&format!("\nDraft preview bytes: {}\n", inert(draft)));
    }
    if let Some(revision) = app.config.accepted_revision {
        text.push_str(&format!(
            "\nAwaiting confirmation of revision {revision}. Press r to read again.\n"
        ));
    } else if app.config.pending.is_some() {
        text.push_str("\nPending command stays bound to its original endpoint and revision.\n");
    }
    if app.config.busy {
        text.push_str("\nApplying…\n");
    }
    if let Some(error) = &app.config.error {
        text.push_str(&format!("\n{}\n", inert(error)));
    }
    text.push_str(&format!(
        "\nLocal download directory: {}\nChange it in the next Download destination prompt.",
        app.download_directory.display()
    ));
    frame.render_widget(
        Paragraph::new(text)
            .style(palette.base())
            .wrap(Wrap { trim: false })
            .scroll((app.detail_scroll, 0)),
        area,
    );
    let y = area.y + area.height.saturating_sub(2);
    button(
        frame,
        app,
        Rect::new(area.x, y, area.width.min(30), 1),
        "[e Edit preview cap]",
        Action::ConfigEdit,
        palette,
    );
    button(
        frame,
        app,
        Rect::new(area.x, y + 1, area.width.min(30), 1),
        "[a Apply / retry command]",
        Action::ConfigApply,
        palette,
    );
}

fn commander(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let Some(view) = &app.commander else {
        frame.render_widget(
            Paragraph::new("Loading Commander… Press r to retry.").style(palette.base()),
            area,
        );
        return;
    };
    let mut labels: Vec<String> = view
        .metrics
        .iter()
        .map(|metric| {
            format!(
                "{}  {} {} [{}]",
                metric.code.replace('_', " "),
                metric
                    .value
                    .map(|value| format!("{value:.0}"))
                    .unwrap_or_else(|| "unknown".into()),
                metric.unit,
                metric.state
            )
        })
        .collect();
    let maximum = view
        .daily
        .iter()
        .filter_map(|day| day.metrics.first()?.value)
        .fold(1.0, f64::max);
    for day in &view.daily {
        let Some(value) = day.metrics.first().and_then(|metric| metric.value) else {
            labels.push(format!("{}  — unavailable", day.date));
            continue;
        };
        labels.push(format!(
            "{}  {:>6.0} {}",
            day.date,
            value,
            "▇".repeat(((value / maximum) * 16.0) as usize)
        ));
    }
    let visible = area.height.saturating_sub(2) as usize;
    let start = app
        .metric_selection
        .saturating_sub(visible.saturating_sub(1));
    for (index, _) in labels.iter().enumerate().skip(start).take(visible) {
        app.hits.push(HitTarget {
            area: Rect::new(
                area.x + 1,
                area.y + 1 + (index - start) as u16,
                area.width.saturating_sub(2),
                1,
            ),
            action: Action::DrillDown(index),
        });
    }
    let list = List::new(
        labels
            .iter()
            .skip(start)
            .take(visible)
            .map(|label| ListItem::new(cell(label, area.width.saturating_sub(4).into()))),
    )
    .block(Block::bordered().title("Commander · Enter opens matching Files"))
    .style(palette.base())
    .highlight_style(palette.selected())
    .highlight_symbol("› ");
    frame.render_stateful_widget(
        list,
        area,
        &mut ListState::default().with_selected(Some(app.metric_selection - start)),
    );
}

pub fn centered(area: Rect, width: u16, height: u16) -> Rect {
    let width = width.min(area.width);
    let height = height.min(area.height);
    Rect::new(
        area.x + (area.width - width) / 2,
        area.y + (area.height - height) / 2,
        width,
        height,
    )
}
