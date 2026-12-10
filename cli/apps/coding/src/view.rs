use crate::{Action, App, live::Control, markdown::Accent, model, timeline::Tone};
use ratatui::{
    Frame,
    layout::{Constraint, Layout, Rect},
    style::{Color, Modifier, Style},
    text::{Line, Span},
    widgets::{Block, Clear, List, ListItem, Paragraph},
};
use wingman_client::api::web_link;
use wingman_client::coding::tool_name;
use wingman_terminal::{
    form::{Form, FormAction},
    reader::Reader,
    shell::HitTarget,
    text::cell,
    theme::{ColorDepth, Palette, convert},
};

#[derive(Clone, Copy)]
pub struct SessionPalette {
    ink: Palette,
    rail: Color,
    prompt: Color,
    composer: Color,
    popup: Color,
    strong: Color,
    code: Color,
    rule: Color,
    table_rule: Color,
}

impl SessionPalette {
    pub fn new(name: &str, depth: ColorDepth) -> anyhow::Result<Self> {
        let mut ink = Palette::new(name, depth)?;
        let colors = match name {
            // Canvas, text, muted, rule, selected, rail, prompt, composer, popup, strong, code.
            "solarized-dark" => [
                0x002b36, 0x839496, 0x81969a, 0x46a5e8, 0x194653, 0x002531, 0x04313c, 0x0b3642,
                0x0a3440, 0xff8d53, 0xa6ad31,
            ],
            "solarized-light" => [
                0xfdf6e3, 0x334b54, 0x526970, 0x006b9f, 0xe0edf0, 0xf0e8d3, 0xf1ead6, 0xeee8d5,
                0xf3eddc, 0xa83d11, 0x546a05,
            ],
            "monokai-dark" => [
                0x272822, 0xf8f8f2, 0xb7b8ae, 0xba94ff, 0x47483e, 0x23241f, 0x2d2e29, 0x36372e,
                0x35362f, 0xfd971f, 0xa6e22e,
            ],
            "monokai-light" => [
                0xf8f5ec, 0x292b24, 0x666454, 0x753991, 0xf3e6ed, 0xf2eddf, 0xf3eddf, 0xf0e9da,
                0xf3ecdf, 0x9b4105, 0x4d6413,
            ],
            "material-dark" => [
                0x141720, 0xedf1f9, 0xa7b1c4, 0xb2bfff, 0x2f3959, 0x161a26, 0x1b2131, 0x222a3d,
                0x222a3d, 0xffbf91, 0x9be0bf,
            ],
            _ => [
                0xf5f6f9, 0x202737, 0x586376, 0x3448a3, 0xe4e9fc, 0xebedf2, 0xeff1f9, 0xe8ecf8,
                0xeceff8, 0x993d15, 0x156346,
            ],
        };
        let [
            background,
            foreground,
            muted,
            accent,
            selection,
            rail,
            prompt,
            composer,
            popup,
            strong,
            code,
        ] = colors.map(|value| convert(value, depth));
        ink.background = background;
        ink.foreground = foreground;
        ink.muted = muted;
        ink.accent = accent;
        ink.selection = selection;
        ink.border = composer;
        Ok(Self {
            ink,
            rail,
            prompt,
            composer,
            popup,
            strong,
            code,
            rule: if name == "solarized-dark" {
                convert(0x268bd2, depth)
            } else {
                accent
            },
            table_rule: if name == "solarized-dark" {
                convert(0x073642, depth)
            } else {
                composer
            },
        })
    }
}

pub fn draw(frame: &mut Frame, app: &mut App, colors: SessionPalette) {
    app.targets.clear();
    let palette = colors.ink;
    let area = frame.area();
    frame.render_widget(Block::new().style(palette.base()), area);
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Min(0),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(area);
    let body = rows[1];
    let tab = Rect::new(area.x, area.y, area.width.min(32), 1.min(area.height));
    let title = app
        .current()
        .filter(|_| app.reading)
        .map_or("Wingman Coding", |item| &item.label);
    frame.render_widget(
        Paragraph::new(Line::from(vec![
            Span::styled(
                if app.reading { " • " } else { "   " },
                Style::new().fg(palette.muted),
            ),
            Span::raw(cell(title, tab.width.saturating_sub(3).into())),
        ]))
        .style(
            palette
                .base()
                .bg(colors.composer)
                .add_modifier(Modifier::BOLD),
        ),
        tab,
    );
    app.targets.push(HitTarget {
        area: tab,
        action: Action::Rail,
    });
    if app.reading {
        let add = Rect::new(
            tab.right(),
            tab.y,
            area.right().saturating_sub(tab.right()).min(3),
            tab.height,
        );
        frame.render_widget(
            Paragraph::new(" + ").style(palette.base().fg(palette.muted)),
            add,
        );
        app.targets.push(HitTarget {
            area: add,
            action: Action::Create,
        });
    }

    let docked = app.rail.is_some() && area.width >= 120;
    if docked {
        let columns = Layout::horizontal([Constraint::Length(31), Constraint::Min(0)]).split(body);
        detail(frame, columns[1], app, colors);
        fleet(
            frame,
            columns[0],
            app,
            Palette {
                background: colors.rail,
                ..palette
            },
        );
    } else {
        detail(frame, body, app, colors);
        if app.rail.is_some() {
            let drawer = Rect::new(body.x, body.y, body.width.min(39), body.height);
            app.targets.retain(|target| !target.area.intersects(drawer));
            frame.render_widget(Clear, drawer);
            fleet(
                frame,
                drawer,
                app,
                Palette {
                    background: colors.rail,
                    ..palette
                },
            );
        }
    }
    footer(frame, rows[2], app, palette);

    if let Some(selected) = app.menu {
        let commands = app.commands();
        let names = commands.iter().map(|(label, _)| *label).collect::<Vec<_>>();
        picker(
            frame,
            app,
            body,
            colors,
            "Commands",
            None,
            &names,
            selected,
            Action::MenuItem,
        );
    } else if let Some(theme) = &app.theme_picker {
        let names = theme.filtered().collect::<Vec<_>>();
        let input = theme.query.clone();
        let selection = theme.selection;
        picker(
            frame,
            app,
            body,
            colors,
            "Theme",
            Some(&input),
            &names,
            selection,
            |index| Action::ChooseTheme(names[index]),
        );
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

fn footer(frame: &mut Frame, area: Rect, app: &mut App, palette: Palette) {
    let area = Rect::new(
        area.x + 2.min(area.width),
        area.y,
        area.width.saturating_sub(4),
        area.height,
    );
    let footer = Layout::horizontal([Constraint::Min(0), Constraint::Length(17)]).split(area);
    let context = app.current().filter(|_| app.reading).map_or_else(
        || app.deployment.clone(),
        |item| {
            let host = model::label(&item.node);
            let host = host.rsplit_once('@').map_or(host, |(_, host)| host);
            format!("{}:{host}", item.workspace)
        },
    );
    let left = app
        .error
        .clone()
        .or_else(|| app.control_status.clone())
        .or_else(|| app.managed.notice.clone())
        .unwrap_or_else(|| {
            if app.write.is_some() {
                "Working…".into()
            } else {
                context
            }
        });
    frame.render_widget(
        Paragraph::new(cell(&left, footer[0].width.into())).style(palette.base().fg(palette.muted)),
        footer[0],
    );
    frame.render_widget(
        Paragraph::new("Ctrl-P commands")
            .right_aligned()
            .style(palette.base().fg(palette.muted)),
        footer[1],
    );
    app.targets.push(HitTarget {
        area: footer[1],
        action: Action::Menu,
    });
}

#[allow(clippy::too_many_arguments)]
fn picker(
    frame: &mut Frame,
    app: &mut App,
    bounds: Rect,
    colors: SessionPalette,
    title: &str,
    input: Option<&wingman_terminal::text::TextInput>,
    names: &[&str],
    selected: usize,
    action: impl Fn(usize) -> Action,
) {
    let width = bounds.width.saturating_sub(4).min(60);
    let height = ((names.len().max(1) as u16) + 4).min(bounds.height);
    let area = Rect::new(
        bounds.x + (bounds.width - width) / 2,
        bounds.y + ((bounds.height - height) / 3).min(8),
        width,
        height,
    );
    frame.render_widget(Clear, area);
    let palette = Palette {
        background: colors.popup,
        ..colors.ink
    };
    frame.render_widget(Block::new().style(palette.base()), area);
    let inner = Rect::new(
        area.x + area.width.min(4),
        area.y,
        area.width.saturating_sub(8),
        area.height,
    );
    let top = Rect::new(
        inner.x,
        inner.y + 1.min(inner.height),
        inner.width,
        inner.height.saturating_sub(1).min(1),
    );
    let header = input.map_or(title, |field| {
        if field.text().is_empty() {
            "Search themes"
        } else {
            field.text()
        }
    });
    let rows = Layout::horizontal([Constraint::Min(0), Constraint::Length(3)]).split(top);
    frame.render_widget(
        Paragraph::new(cell(header, rows[0].width.into())).style(palette.base().fg(
            if input.is_some_and(|field| field.text().is_empty()) {
                palette.muted
            } else {
                palette.foreground
            },
        )),
        rows[0],
    );
    frame.render_widget(
        Paragraph::new("Esc").style(palette.base().fg(palette.muted)),
        rows[1],
    );
    if let Some(field) = input
        && rows[0].width > 0
        && rows[0].height > 0
    {
        frame.set_cursor_position((
            rows[0].x + field.cursor_columns().min(rows[0].width as usize - 1) as u16,
            rows[0].y,
        ));
    }
    app.targets.clear();
    let available = usize::from(area.height.saturating_sub(4));
    let start = selected.saturating_sub(available.saturating_sub(1));
    for (row, (index, name)) in names
        .iter()
        .enumerate()
        .skip(start)
        .take(available)
        .enumerate()
    {
        let row = Rect::new(area.x, area.y + 3 + row as u16, area.width, 1);
        let style = if index == selected {
            palette.selected()
        } else {
            palette.base()
        };
        let symbol = if index == selected { "▎   " } else { "    " };
        frame.render_widget(
            Paragraph::new(Line::styled(
                format!("{symbol}{}", cell(name, inner.width.into())),
                style,
            ))
            .style(style),
            row,
        );
        app.targets.push(HitTarget {
            area: row,
            action: action(index),
        });
    }
    if names.is_empty() && available > 0 {
        frame.render_widget(
            Paragraph::new("No themes").style(palette.base()),
            Rect::new(inner.x, inner.y + 3, inner.width, 1),
        );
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
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Min(0),
        Constraint::Length(1),
    ])
    .split(inner);
    frame.render_widget(block, area);
    frame.render_widget(
        Paragraph::new("+ New thread").style(palette.base().fg(palette.accent)),
        rows[0],
    );
    app.targets.push(HitTarget {
        area: rows[0],
        action: Action::Create,
    });
    let Some(page) = &app.fleet else {
        let message = if app.job.is_some() {
            "Loading fleet…"
        } else {
            "Connect to Hangar."
        };
        frame.render_widget(Paragraph::new(message).style(palette.base()), rows[1]);
        return;
    };
    if page.items.is_empty() {
        frame.render_widget(
            Paragraph::new("No instances.").style(palette.base()),
            rows[1],
        );
    } else {
        let width = rows[1].width.saturating_sub(2) as usize;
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
            let host = cell(&format!("{host} · {}", i.workspace), width);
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
            rows[1],
            &mut app.selection,
        );
        for (row, instance) in page.items.iter().skip(app.selection.offset()).enumerate() {
            let y = rows[1].y.saturating_add((row * 2) as u16);
            let height = rows[1].bottom().saturating_sub(y).min(2);
            if height == 0 {
                break;
            }
            app.targets.push(HitTarget {
                area: Rect::new(rows[1].x, y, rows[1].width, height),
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
        rows[2],
    );
}

fn detail(frame: &mut Frame, area: Rect, app: &mut App, colors: SessionPalette) {
    let palette = colors.ink;
    let inner = Rect::new(
        area.x.saturating_add(2),
        area.y,
        area.width.saturating_sub(4),
        area.height,
    );
    let Some(instance) = app.current().filter(|_| app.reading) else {
        let label = if app.job.is_some() {
            "Opening thread…"
        } else if app.client.is_none() {
            "Connect to Hangar · c"
        } else {
            "+ New thread"
        };
        let target = Rect::new(
            inner.x,
            inner.y + inner.height.min(2),
            inner.width.min(26),
            inner.height.saturating_sub(2).min(1),
        );
        frame.render_widget(
            Paragraph::new(label).style(palette.base().fg(palette.accent)),
            target,
        );
        if app.job.is_none() {
            app.targets.push(HitTarget {
                area: target,
                action: if app.client.is_some() {
                    Action::Create
                } else {
                    Action::Connection
                },
            });
        }
        return;
    };
    let width = usize::from(inner.width.saturating_sub(3)).max(1);
    let mut heading = Vec::new();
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
        draft.text.row_count(width.saturating_sub(2)).clamp(1, 5) as u16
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
        Constraint::Length(if compose { editor_height + 4 } else { 0 }),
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
    } else if app.transcript.is_some() {
        app.detail_rows = rows[1].height.into();
        if app.timeline.width != width {
            app.detail_cols = width;
            app.refresh_timeline();
        } else {
            app.reader.resize(width);
        }
        if app.pending_end {
            app.reader.end(app.detail_rows);
            app.pending_end = false;
        }
        for (index, (offset, text)) in app.reader.visible_with_offsets(app.detail_rows).enumerate()
        {
            let row = app
                .timeline
                .rows
                .partition_point(|row| row.offset <= offset)
                .checked_sub(1)
                .map(|position| &app.timeline.rows[position]);
            let band = Rect::new(rows[1].x, rows[1].y + index as u16, rows[1].width, 1);
            let mut style = match row.map(|row| row.tone) {
                Some(Tone::Prompt) => palette.base().bg(colors.prompt),
                Some(Tone::Detail) => palette.base().fg(palette.muted),
                Some(Tone::Heading) => palette.base().fg(palette.accent),
                Some(Tone::Added) => palette.base().fg(palette.good),
                Some(Tone::Failed) => palette.base().fg(palette.bad),
                Some(Tone::Body) | None => palette.base(),
            };
            if row.is_some_and(|row| matches!(row.tone, Tone::Prompt)) {
                frame.render_widget(Block::new().style(style), band);
                rule(frame, band, colors.rule, colors.prompt);
            }
            if let Some(key) = row.and_then(|row| row.disclosure.as_ref()) {
                app.targets.push(HitTarget {
                    area: band,
                    action: Action::Disclose(key.clone()),
                });
                if app.timeline.selected.as_ref() == Some(key) && !app.composing {
                    style = style.add_modifier(Modifier::REVERSED);
                }
            }
            let bounds = inset(band, 3, 0);
            let line = row.map_or_else(
                || Line::styled(text, style),
                |row| rich_line(offset, text, &row.accents, style, colors),
            );
            frame.render_widget(Paragraph::new(line), bounds);
        }
        let window = app.transcript.as_ref().expect("current transcript");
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
        composer(frame, rows[4], app, colors);
    }
}

fn rich_line<'a>(
    offset: usize,
    text: &'a str,
    accents: &[(std::ops::Range<usize>, Accent)],
    style: Style,
    colors: SessionPalette,
) -> Line<'a> {
    let limit = offset + text.len();
    let mut at = offset;
    let mut spans = Vec::new();
    for (range, accent) in accents {
        let start = range.start.max(offset);
        let end = range.end.min(limit);
        if start >= end {
            continue;
        }
        if at < start {
            spans.push(Span::styled(&text[at - offset..start - offset], style));
        }
        let mark = match accent {
            Accent::Strong => style.fg(colors.strong).add_modifier(Modifier::BOLD),
            Accent::Code => style.fg(colors.code),
            Accent::Link => style
                .fg(colors.ink.accent)
                .add_modifier(Modifier::UNDERLINED),
            Accent::Marker => style.fg(colors.ink.accent),
            Accent::TableHeader => style.fg(colors.ink.accent).add_modifier(Modifier::BOLD),
            Accent::Rule => style.fg(colors.table_rule),
        };
        spans.push(Span::styled(&text[start - offset..end - offset], mark));
        at = end;
    }
    if at < limit {
        spans.push(Span::styled(&text[at - offset..], style));
    }
    Line::from(spans)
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

fn inset(area: Rect, left: u16, right: u16) -> Rect {
    Rect::new(
        area.x.saturating_add(area.width.min(left)),
        area.y,
        area.width.saturating_sub(left + right),
        area.height,
    )
}

fn rule(frame: &mut Frame, area: Rect, foreground: Color, background: Color) {
    if area.width > 0 {
        let style = ratatui::style::Style::default()
            .fg(foreground)
            .bg(background);
        for y in area.y..area.bottom() {
            frame.render_widget(Paragraph::new("│").style(style), Rect::new(area.x, y, 1, 1));
        }
    }
}

fn composer(frame: &mut Frame, area: Rect, app: &mut App, colors: SessionPalette) {
    let palette = colors.ink;
    let pending = app.draft().is_some_and(|draft| draft.pending.is_some());
    let focused = app.composing;
    let can_send = app.can_send();
    let editor = Palette {
        background: colors.composer,
        ..palette
    };
    let content = inset(area, 3, 2);
    let top = Rect::new(area.x, area.y, area.width, area.height.saturating_sub(1));
    frame.render_widget(Block::new().style(editor.base()), top);
    rule(frame, top, colors.rule, palette.background);
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Min(0),
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(content);
    if area.height >= 5 && area.width > 0 {
        let style = palette.base().fg(colors.composer);
        let bottom = Rect::new(area.x, rows[4].y, area.width, 1);
        frame.render_widget(
            Paragraph::new("▀".repeat(usize::from(area.width))).style(style),
            bottom,
        );
        frame.render_widget(
            Paragraph::new("╵").style(palette.base().fg(colors.rule)),
            Rect::new(area.x, bottom.y, 1, 1),
        );
    }
    let metadata = app.current().map(|instance| {
        let role = cell(
            model::label(instance.template.as_ref().unwrap_or(&instance.group)),
            usize::from(content.width),
        );
        let effort = if instance.effort.is_empty() {
            String::new()
        } else {
            format!(" · {}", instance.effort)
        };
        let model = format!(
            " · {} {}{effort}",
            model::model_name(&instance.model),
            tool_name(&instance.connector)
        );
        (role, model)
    });
    let files = if let Some(draft) = app.draft_mut() {
        draft.text.draw(frame, rows[1], editor, focused);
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
            area: rows[1],
            action: Action::Compose,
        });
    }
    let send = can_send
        && app
            .draft()
            .is_some_and(|draft| !draft.text.text().is_empty() || !draft.attachments.is_empty());
    let attach = send && !pending && app.file_store.url.is_some();
    let send_label = if pending { "Recover" } else { "Send" };
    let toolbar = Layout::horizontal([
        Constraint::Min(0),
        Constraint::Length(if attach { 9 } else { 0 }),
        Constraint::Length(if pending {
            8
        } else if send {
            6
        } else {
            0
        }),
    ])
    .split(rows[3]);
    if let Some((role, rest)) = metadata {
        use ratatui::text::Span;
        use unicode_width::UnicodeWidthStr;
        let room = usize::from(toolbar[0].width).saturating_sub(role.width());
        let rest = if files.is_empty() {
            rest
        } else {
            format!("{rest} · {files}")
        };
        frame.render_widget(
            Paragraph::new(Line::from(vec![
                Span::styled(
                    cell(&role, toolbar[0].width.into()),
                    editor.base().fg(palette.accent),
                ),
                Span::styled(cell(&rest, room), editor.base().fg(palette.muted)),
            ])),
            toolbar[0],
        );
        if app.model_settings_available() {
            app.targets.push(HitTarget {
                area: toolbar[0],
                action: Action::Settings,
            });
        }
    }
    if attach {
        frame.render_widget(
            Paragraph::new("Attach")
                .right_aligned()
                .style(editor.base().fg(palette.muted)),
            toolbar[1],
        );
        app.targets.push(HitTarget {
            area: toolbar[1],
            action: Action::Attach,
        });
    }
    if toolbar[2].width > 0 {
        frame.render_widget(
            Paragraph::new(send_label)
                .right_aligned()
                .style(editor.base().fg(palette.accent)),
            toolbar[2],
        );
        app.targets.push(HitTarget {
            area: toolbar[2],
            action: Action::Send,
        });
    }
}
