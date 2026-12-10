use crate::{Action, App, live::Control, model, timeline::Tone};
use ratatui::{
    Frame,
    layout::{Constraint, Layout, Rect},
    style::Modifier,
    text::Line,
    widgets::{Block, Borders, Clear, List, ListItem, Paragraph},
};
use wingman_client::api::web_link;
use wingman_client::coding::tool_name;
use wingman_terminal::{
    form::{Form, FormAction},
    reader::Reader,
    shell::{HitTarget, Shell},
    text::cell,
    theme::Palette,
};

pub fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.targets.clear();
    let status = if let Some(error) = &app.error {
        format!("{error} · r Retry · c Connection")
    } else if app.write.is_some() {
        "Working…".into()
    } else if let Some(status) = &app.control_status {
        status.clone()
    } else if let Some(notice) = &app.managed.notice {
        notice.clone()
    } else if app.job.is_some() && !app.reading {
        "Loading…".into()
    } else if app.composing {
        "Ctrl-S Send · Enter New line · Esc Back to Conversation".into()
    } else if app.reading {
        "Esc Threads · Tab Work · ↵ Expand · i Edit · o Model · Ctrl-P Actions".into()
    } else {
        "↵ Open · n New · PgUp/Dn Pages · h Ended · t Theme · ? Help".into()
    };
    let links = [
        if app.history {
            "Show open"
        } else {
            "Show ended"
        },
        "New thread",
        "Connection",
        "Next theme",
        "Help",
    ];
    let deployment = app.deployment.clone();
    let shell = Shell {
        title: "Wingman Coding",
        deployment: &deployment,
        navigation: &links,
        selected: 0,
        navigation_open: app.menu,
        status: &status,
    };
    let areas = shell.draw(frame, palette);
    let body = areas.body;
    let menu_area = areas.navigation;
    if app.form.is_none() && !app.help {
        app.targets.push(HitTarget {
            area: areas.menu,
            action: Action::Menu,
        });
    }

    if body.width >= 120 && app.rail && app.reading {
        let columns = Layout::horizontal([Constraint::Length(31), Constraint::Min(0)]).split(body);
        fleet(frame, columns[0], app, palette);
        detail(frame, columns[1], app, palette);
    } else if app.reading {
        detail(frame, body, app, palette);
    } else {
        fleet(frame, body, app, palette);
    }

    if app.menu {
        shell.draw_navigation(frame, menu_area, palette);
        app.targets.retain(|hit| !hit.area.intersects(menu_area));
        for (row, action) in [
            Action::History,
            Action::Create,
            Action::Connection,
            Action::Theme,
            Action::Help,
        ]
        .into_iter()
        .enumerate()
        .take(menu_area.height.into())
        {
            app.targets.push(HitTarget {
                area: Rect::new(menu_area.x, menu_area.y + row as u16, menu_area.width, 1),
                action,
            });
        }
    }

    if app.help {
        frame.render_widget(Clear, body);
        frame.render_widget(
            Paragraph::new(vec![
                Line::from("↑↓ / j k   Select or scroll"),
                Line::from("Enter / →  Open Conversation"),
                Line::from("Esc / ←    Back to fleet"),
                Line::from("[ / ]      Earlier or later page"),
                Line::from("PgUp/Dn    Fleet pages or scroll by a screen"),
                Line::from("Home / End Start or end"),
                Line::from("r          Refresh fleet or open latest messages"),
                Line::from("h          Open / ended instances"),
                Line::from("n          New thread"),
                Line::from("i          Edit message"),
                Line::from("a / x      Attach file / Remove last attachment"),
                Line::from("Ctrl-S     Send or recover submission"),
                Line::from(
                    "Tab / Enter  Select and expand one work item
                l          Toggle thread list on wide terminals",
                ),
                Line::from("o          Change model and reasoning (idle thread)"),
                Line::from("s / b      Steer / Interrupt active turn"),
                Line::from("d / u      Requests / Retry control"),
                Line::from("w          Project or Task workflow"),
                Line::from("c          Hangar connection"),
                Line::from(format!("t          Next theme · {}", app.settings.theme)),
                Line::from("q          Quit"),
                Line::from("Ctrl-Z     Suspend"),
                Line::from("Press any key to return."),
            ])
            .style(palette.base())
            .block(Block::bordered().title("Keyboard shortcuts")),
            body,
        );
        app.targets.clear();
    }
    if let Some(dialog) = &mut app.managed.dialog {
        app.targets = overlay(
            frame,
            body,
            palette,
            (&dialog.form, &mut dialog.details),
            "Formation details · PgUp/PgDn",
            7,
            Action::ManagedForm,
        );
    } else if let Some(dialog) = &mut app.live_dialog {
        app.targets = overlay(
            frame,
            body,
            palette,
            (&dialog.form, &mut dialog.details),
            "Request details · PgUp/PgDn",
            5,
            Action::LiveForm,
        );
    } else if let Some(form) = &app.form {
        app.targets = form
            .draw(frame, body, palette)
            .into_iter()
            .map(|target| HitTarget {
                area: target.area,
                action: Action::Form(target.action),
            })
            .collect();
    }
}

fn overlay(
    frame: &mut Frame,
    body: Rect,
    palette: Palette,
    content: (&Form, &mut Reader),
    title: &str,
    height: u16,
    action: fn(FormAction) -> Action,
) -> Vec<HitTarget<Action>> {
    frame.render_widget(Clear, body);
    let areas = Layout::vertical([Constraint::Min(0), Constraint::Length(height)]).split(body);
    let (form, reader) = content;
    let targets = form
        .draw(frame, areas[0], palette)
        .into_iter()
        .map(|hit| HitTarget {
            area: hit.area,
            action: action(hit.action),
        })
        .collect();
    let block = Block::bordered().title(title);
    let details = block.inner(areas[1]);
    frame.render_widget(block.style(palette.base()), areas[1]);
    reader.resize(details.width.into());
    let lines = reader
        .visible(details.height.into())
        .map(Line::raw)
        .collect::<Vec<_>>();
    frame.render_widget(Paragraph::new(lines).style(palette.base()), details);
    targets
}

fn fleet(frame: &mut Frame, area: Rect, app: &mut App, palette: Palette) {
    let title = if app.history {
        "Ended threads"
    } else {
        "Open threads"
    };
    let block = Block::bordered().title(title).style(palette.base());
    let inner = block.inner(area);
    let rows = Layout::vertical([Constraint::Min(0), Constraint::Length(1)]).split(inner);
    frame.render_widget(block, area);
    let Some(page) = &app.fleet else {
        let message = if app.job.is_some() {
            "Loading fleet…"
        } else {
            "Connect to Hangar."
        };
        frame.render_widget(Paragraph::new(message).style(palette.base()), rows[0]);
        return;
    };
    if page.items.is_empty() {
        frame.render_widget(
            Paragraph::new("No instances.").style(palette.base()),
            rows[0],
        );
    } else {
        let width = rows[0].width.saturating_sub(2) as usize;
        let items = page.items.iter().map(|i| {
            let caption = if i.reachability == "offline" {
                format!("{} · Offline", i.label)
            } else if i.waiting_for_decision {
                format!("{} · Decision needed", i.label)
            } else if i.status != "idle" {
                format!("{} · {}", i.label, i.status)
            } else {
                i.label.clone()
            };
            let name = cell(&caption, width);
            let location = model::label(&i.node);
            let host = location.rsplit_once('@').map_or(location, |(_, host)| host);
            let host = cell(&format!("{host} · {}", tool_name(&i.connector)), width);
            ListItem::new(vec![
                Line::from(name).style(palette.base().add_modifier(Modifier::BOLD)),
                Line::from(host).style(palette.base().fg(palette.muted)),
            ])
        });
        frame.render_stateful_widget(
            List::new(items)
                .style(palette.base())
                .highlight_style(palette.selected())
                .highlight_symbol("› "),
            rows[0],
            &mut app.selection,
        );
        for (row, instance) in page.items.iter().skip(app.selection.offset()).enumerate() {
            let y = rows[0].y.saturating_add((row * 2) as u16);
            let height = rows[0].bottom().saturating_sub(y).min(2);
            if height == 0 {
                break;
            }
            app.targets.push(HitTarget {
                area: Rect::new(rows[0].x, y, rows[0].width, height),
                action: Action::Navigate(instance.id.clone()),
            });
        }
    }
    let pagination = match (app.back.is_empty(), page.next_cursor.is_some()) {
        (true, true) => "Page Down · Next",
        (false, true) => "Page Up · Previous    Page Down · Next",
        (false, false) => "Page Up · Previous",
        (true, false) => "",
    };
    frame.render_widget(
        Paragraph::new(pagination).style(palette.base().fg(palette.muted)),
        rows[1],
    );
}

fn detail(frame: &mut Frame, area: Rect, app: &mut App, palette: Palette) {
    let inner = Rect::new(
        area.x.saturating_add(2),
        area.y,
        area.width.saturating_sub(4),
        area.height,
    );
    let Some(instance) = app.current() else {
        return;
    };
    let width = inner.width.into();
    let host = model::label(&instance.node);
    let host = host.rsplit_once('@').map_or(host, |(_, host)| host);
    let workspace = std::path::Path::new(&instance.workspace)
        .file_name()
        .and_then(|part| part.to_str())
        .unwrap_or("/");
    let mut heading = vec![
        Line::from(cell(
            &format!("{}  /  {host} · {workspace}", instance.label),
            width,
        ))
        .style(palette.base().add_modifier(Modifier::BOLD)),
    ];
    if app.prepared {
        for context in [
            format!(
                "{} · {}",
                model::label(&instance.group),
                instance.reachability
            ),
            instance.workspace.clone(),
            instance.id.clone(),
        ] {
            heading.push(Line::from(cell(&context, width)));
        }
        if let Some(project) = &instance.project_id {
            heading.push(Line::from(cell(&format!("Project {project}"), width)));
        }
    }
    if app.reading
        && let Some(state) = &app.coding
    {
        if let Some(decision) = state.requests.iter().find(|decision| !decision.closed) {
            heading.push(
                Line::from(cell(
                    &format!("Decision needed · {}", decision.prompt.title),
                    width,
                ))
                .style(palette.base().fg(palette.accent)),
            );
        }
        if let Some(id) = &state.task_id
            && app.managed.records.is_none()
            && !app.managed.loading()
        {
            heading.push(Line::from(cell(&format!("Assigned Task {id}"), width)));
        }
        if let Some(turn) = &state.turn
            && (app.active_turn()
                || turn.error_code.is_some()
                || turn.stop_reason.as_deref() == Some("cancelled")
                || turn.project_launch.is_some())
        {
            let state = if turn.stop_reason.as_deref() == Some("cancelled") {
                "cancelled"
            } else {
                &turn.state
            };
            let status = match &turn.error_code {
                Some(error) => format!("Turn {state} · {error}"),
                None => format!("Turn {state}"),
            };
            if turn.error_code.is_some() || state == "cancelled" {
                heading.push(Line::from(cell(&status, width)));
            }
            if let Some(project) = &turn.project_launch {
                let url = web_link(
                    app.meta.as_ref(),
                    "formation",
                    &["projects", &project.project_id],
                    &[],
                );
                let id = url
                    .as_ref()
                    .map_or(project.project_id.as_str(), |url| url.as_str());
                for row in [
                    format!("Project created · {}", project.name),
                    id.into(),
                    project.delegation_status(),
                ] {
                    heading.push(Line::from(cell(&row, width)));
                }
            }
        }
    }
    if app.reading {
        heading.extend(
            app.managed
                .summary()
                .into_iter()
                .map(|text| Line::from(cell(&text, width))),
        );
        if let Some(count) = app
            .draft()
            .map(|draft| draft.attachments.len())
            .filter(|count| *count > 0)
            && app.managed.attachments_enabled()
        {
            heading.push(Line::from(format!("Attachments · {count}")));
        }
    }
    if app.reading
        && let Some(error) = &app.live.unavailable
    {
        heading.push(Line::from(cell(
            &format!("Live activity offline · {error}"),
            width,
        )));
    }
    let buttons = if app.reading {
        turn_buttons(app)
    } else {
        vec![]
    };
    let compose = app.reading && app.can_edit_draft();
    let editor_height = app.draft().map_or(1, |draft| {
        let wrap_width = width.saturating_sub(2).max(1);
        draft
            .text
            .text()
            .split('\n')
            .map(|line| line.len().max(1).div_ceil(wrap_width))
            .sum::<usize>()
            .clamp(1, 5) as u16
    });
    let paged = app
        .transcript
        .as_ref()
        .is_some_and(|page| page.previous_cursor.is_some() || page.next_cursor.is_some());
    let rows = Layout::vertical([
        Constraint::Length(heading.len() as u16 + 1),
        Constraint::Min(0),
        Constraint::Length(u16::from(paged)),
        Constraint::Length(u16::from(!buttons.is_empty())),
        Constraint::Length(if compose { editor_height + 1 } else { 0 }),
    ])
    .split(inner);
    frame.render_widget(
        Paragraph::new(heading).style(palette.base().fg(palette.muted)),
        rows[0],
    );
    if !app.reading {
        frame.render_widget(
            Paragraph::new("Enter to open Conversation").style(palette.base().fg(palette.accent)),
            rows[1],
        );
    } else if instance.conversation_id.is_none() {
        frame.render_widget(Paragraph::new("No Conversation attached."), rows[1]);
    } else if let Some(window) = &app.transcript {
        app.detail_rows = rows[1].height.into();
        app.detail_cols = width;
        app.reader.resize(width);
        if app.pending_end {
            app.reader.end(app.detail_rows);
            app.pending_end = false;
        }
        let text: Vec<_> = app
            .reader
            .visible_with_offsets(app.detail_rows)
            .enumerate()
            .map(|(index, (offset, text))| {
                let row = app
                    .timeline
                    .rows
                    .partition_point(|row| row.offset <= offset)
                    .checked_sub(1)
                    .map(|position| &app.timeline.rows[position]);
                let style = match row.map(|row| row.tone) {
                    Some(Tone::Prompt) => palette.base().bg(palette.selection),
                    Some(Tone::Detail) => palette.base().fg(palette.muted),
                    Some(Tone::Heading) => palette.base().fg(palette.accent),
                    Some(Tone::Added) => palette.base().fg(palette.good),
                    Some(Tone::Failed) => palette.base().fg(palette.bad),
                    Some(Tone::Body) | None => palette.base(),
                };
                if let Some(key) = row.and_then(|row| row.disclosure.as_ref()) {
                    app.targets.push(HitTarget {
                        area: Rect::new(rows[1].x, rows[1].y + index as u16, rows[1].width, 1),
                        action: Action::Disclose(key.clone()),
                    });
                    if app.timeline.selected.as_ref() == Some(key) && !app.composing {
                        return Line::styled(text, style.add_modifier(Modifier::REVERSED));
                    }
                }
                Line::styled(text, style)
            })
            .collect();
        frame.render_widget(Paragraph::new(text).style(palette.base()), rows[1]);
        let earlier = if window.previous_cursor.is_some() {
            "[ Earlier    "
        } else {
            ""
        };
        let later = if window.next_cursor.is_some() {
            "] Later    "
        } else {
            ""
        };
        if paged {
            frame.render_widget(
                Paragraph::new(format!("{earlier}{later}End Latest"))
                    .style(palette.base().fg(palette.muted)),
                rows[2],
            );
        }
    } else if app.job.is_some() {
        frame.render_widget(Paragraph::new("Loading Conversation…"), rows[1]);
    }
    let mut x = rows[3].x;
    for (label, action) in buttons {
        let width = (label.len() as u16 + 2).min(rows[3].right().saturating_sub(x));
        if width == 0 {
            break;
        }
        let area = Rect::new(x, rows[3].y, width, rows[3].height);
        frame.render_widget(
            Paragraph::new(label).style(palette.base().fg(palette.accent)),
            area,
        );
        app.targets.push(HitTarget { area, action });
        x += width;
    }
    if compose {
        composer(frame, rows[4], app, palette);
    }
}

fn turn_buttons(app: &App) -> Vec<(&'static str, Action)> {
    let mut buttons = vec![];
    if let Some(state) = &app.coding
        && let Some(turn) = &state.turn
    {
        if app.has_action("steer") {
            buttons.push((
                "[s Steer]",
                Action::Control(Control::Steer, turn.request_id.clone()),
            ));
        }
        if app.has_action("interrupt") {
            buttons.push((
                "[b Interrupt]",
                Action::Control(Control::Interrupt, turn.request_id.clone()),
            ));
        }
        if !state.requests.is_empty() {
            let label = if app.has_action("answer") {
                "[d Answer]"
            } else {
                "[d Decisions]"
            };
            buttons.insert(0, (label, Action::Decisions(turn.request_id.clone())));
        }
    }
    if let Some(target) = &app.managed.target {
        buttons.push(("[w Work]", Action::Manage(target.clone())));
        if app.managed.attachments_enabled() {
            buttons.push(("[a Attach]", Action::Attach));
        }
    }
    if app
        .scope()
        .is_some_and(|scope| app.pending_control.contains_key(&scope))
    {
        buttons.push(("[u Retry control]", Action::RetryControl));
    }
    buttons
}

fn composer(frame: &mut Frame, area: Rect, app: &mut App, palette: Palette) {
    let pending = app.draft().is_some_and(|draft| draft.pending.is_some());
    let focused = app.composing;
    let can_send = app.can_send();
    let block = Block::default()
        .borders(Borders::LEFT)
        .border_style(palette.base().fg(if focused {
            palette.accent
        } else {
            palette.border
        }))
        .style(palette.base().bg(palette.selection));
    let content = block.inner(area);
    frame.render_widget(block, area);
    let rows = Layout::vertical([Constraint::Min(0), Constraint::Length(1)]).split(content);
    let model = app
        .current()
        .map(|instance| {
            format!(
                "{} · {}",
                tool_name(&instance.connector),
                model::model_name(&instance.model)
            )
        })
        .unwrap_or_default();
    let editor_palette = Palette {
        background: palette.selection,
        ..palette
    };
    let files = if let Some(draft) = app.draft_mut() {
        if focused || !draft.text.text().is_empty() {
            draft.text.draw(frame, rows[0], editor_palette, focused);
        } else {
            frame.render_widget(
                Paragraph::new(" Ask a follow-up… · i Edit")
                    .style(editor_palette.base().fg(palette.muted)),
                rows[0],
            );
        }
        draft
            .attachments
            .iter()
            .map(|file| file.filename.as_str())
            .collect::<Vec<_>>()
            .join(", ")
    } else {
        String::new()
    };
    if !pending {
        app.targets.push(HitTarget {
            area: rows[0],
            action: Action::Compose,
        });
    }
    let buttons = Layout::horizontal([
        Constraint::Min(0),
        Constraint::Length(if can_send && !pending && app.file_store.url.is_some() {
            12
        } else {
            0
        }),
        Constraint::Length(if can_send || pending { 17 } else { 0 }),
    ])
    .split(rows[1]);
    let details = if files.is_empty() {
        model
    } else {
        format!("{model} · {files}")
    };
    frame.render_widget(
        Paragraph::new(cell(&details, buttons[0].width.into()))
            .style(editor_palette.base().fg(palette.muted)),
        buttons[0],
    );
    if app.model_settings_available() {
        app.targets.push(HitTarget {
            area: buttons[0],
            action: Action::Settings,
        });
    }
    if buttons[1].width > 0 {
        frame.render_widget(
            Paragraph::new(" a Attach").style(editor_palette.base().fg(palette.accent)),
            buttons[1],
        );
        app.targets.push(HitTarget {
            area: buttons[1],
            action: Action::Attach,
        });
    }
    if buttons[2].width > 0 {
        let send = if pending {
            " Ctrl-S Recover"
        } else {
            " Ctrl-S Send"
        };
        frame.render_widget(
            Paragraph::new(send).style(editor_palette.base().fg(palette.accent)),
            buttons[2],
        );
        app.targets.push(HitTarget {
            area: buttons[2],
            action: Action::Send,
        });
    }
}
