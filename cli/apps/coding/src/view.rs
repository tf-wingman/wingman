use crate::{Action, App, model};
use ratatui::{
    Frame,
    layout::{Constraint, Layout, Rect},
    style::Modifier,
    text::Line,
    widgets::{Block, Clear, List, ListItem, Paragraph},
};
use wingman_terminal::{
    shell::{HitTarget, Shell},
    text::cell,
    theme::Palette,
};

pub fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.targets.clear();
    let status = if let Some(error) = &app.error {
        format!("{error} · r Retry · c Connection")
    } else if app.job.is_some() {
        "Loading…".into()
    } else if app.reading {
        "Esc Fleet · ↑↓ Scroll · [ ] Pages · r Latest · ? Help".into()
    } else {
        "↵ Open · PgUp/Dn Pages · h Open/Ended · t Theme · ? Help".into()
    };
    let links = [
        if app.history {
            "Show open"
        } else {
            "Show ended"
        },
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

    if body.width >= 100 && frame.area().width >= 120 {
        let columns = Layout::horizontal([Constraint::Length(48), Constraint::Min(0)]).split(body);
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
    if let Some(form) = &app.form {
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

fn fleet(frame: &mut Frame, area: Rect, app: &mut App, palette: Palette) {
    let title = if app.history {
        "Ended instances"
    } else {
        "Open instances"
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
            let name = cell(
                &format!("{} · {} · {}", i.label, i.status, i.reachability),
                width,
            );
            let host = cell(
                &format!(
                    "{} · {} · {}",
                    model::label(&i.node),
                    i.connector,
                    model::label(&i.group)
                ),
                width,
            );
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
    let block = Block::bordered()
        .title("Conversation")
        .style(palette.base());
    let inner = block.inner(area);
    frame.render_widget(block, area);
    let Some(instance) = app.current() else {
        return;
    };
    let width = inner.width.into();
    let mut heading = vec![
        Line::from(cell(&instance.label, width)).style(palette.base().add_modifier(Modifier::BOLD)),
        Line::from(cell(
            &format!(
                "{} · {} · {} · {}",
                model::label(&instance.node),
                instance.connector,
                instance.status,
                instance.reachability
            ),
            width,
        )),
        Line::from(cell(
            &format!("{} · {}", model::label(&instance.group), instance.model),
            width,
        )),
        Line::from(cell(&instance.workspace, width)),
    ];
    if let Some(project) = &instance.project_id {
        heading.push(Line::from(cell(&format!("Project {project}"), width)));
    }
    let rows = Layout::vertical([
        Constraint::Length(heading.len() as u16 + 1),
        Constraint::Min(0),
        Constraint::Length(1),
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
        let text: Vec<_> = app.reader.visible(app.detail_rows).map(Line::raw).collect();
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
        frame.render_widget(
            Paragraph::new(format!("{earlier}{later}r Latest"))
                .style(palette.base().fg(palette.muted)),
            rows[2],
        );
    } else if app.job.is_some() {
        frame.render_widget(Paragraph::new("Loading Conversation…"), rows[1]);
    }
}
