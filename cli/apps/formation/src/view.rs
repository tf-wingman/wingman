//! Bounded board columns and inert Project/Task inspection share the terminal shell.

use crate::app::{Action, App, Detail, Section};
use crate::model::{LaneCode, Project, Task, label};
use ratatui::{
    Frame,
    layout::{Constraint, Layout, Rect},
    text::Line,
    widgets::{Block, Clear, List, ListItem, ListState, Paragraph},
};
use wingman_terminal::{
    shell::{HitTarget, Shell},
    text::cell,
    theme::Palette,
};

pub fn commands() -> Vec<(&'static str, Action)> {
    vec![
        ("Board", Action::Navigate(Section::Board)),
        ("Projects", Action::Navigate(Section::Projects)),
        ("Reports", Action::Navigate(Section::Reports)),
        ("Commander", Action::Navigate(Section::Commander)),
        ("Config", Action::Navigate(Section::Config)),
        ("Connection", Action::Navigate(Section::Connection)),
        ("Filters / search", Action::Filter),
        ("Refresh / reconnect", Action::Refresh),
        ("Help", Action::Help),
        ("Quit", Action::Quit),
    ]
}
fn button(
    frame: &mut Frame,
    app: &mut App,
    area: Rect,
    text: &str,
    action: Action,
    palette: Palette,
) {
    if area.width == 0 || area.height == 0 {
        return;
    }
    let style = if app.keyboard_focus.as_ref() == Some(&action) {
        palette.selected()
    } else {
        palette.base().fg(palette.accent)
    };
    frame.render_widget(
        Paragraph::new(cell(text, area.width.into())).style(style),
        area,
    );
    app.hits.push(HitTarget { area, action });
}
fn toolbar(
    frame: &mut Frame,
    app: &mut App,
    area: Rect,
    controls: Vec<(String, Action)>,
    palette: Palette,
) {
    if controls.is_empty() {
        return;
    }
    let columns = Layout::horizontal(vec![
        Constraint::Ratio(1, controls.len() as u32);
        controls.len()
    ])
    .split(area);
    for ((text, action), area) in controls.into_iter().zip(columns.iter()) {
        button(frame, app, *area, &text, action, palette);
    }
}
pub fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.hits.clear();
    app.list_areas.clear();
    app.projects_area = Rect::default();
    app.history_area = Rect::default();
    app.analytics_area = Rect::default();
    app.detail_area = Rect::default();
    let deployment = app
        .meta
        .as_ref()
        .map(|meta| label(&meta.deployment))
        .unwrap_or("Disconnected")
        .to_owned();
    let status = app
        .error
        .as_deref()
        .or(match app.section {
            Section::Board => app.board.error.as_deref().or(app
                .board
                .selection_removed
                .then_some("Selected Task is no longer on this board.")),
            Section::Projects => app.projects.error.as_deref(),
            Section::Reports | Section::Commander => app.analytics.error.as_deref(),
            Section::Config => app.configuration.error.as_deref(),
            Section::Connection => None,
        })
        .unwrap_or(&app.status)
        .to_owned();
    let shell = Shell {
        title: "Wingman Formation",
        deployment: &deployment,
        navigation: &Section::LABELS,
        selected: app.nav_selected,
        navigation_open: app.navigation,
        status: &status,
    };
    let areas = shell.draw(frame, palette);
    let rows = Layout::vertical([Constraint::Min(0), Constraint::Length(1)]).split(areas.body);
    let detail = app.detail_id.is_some();
    let wide = frame.area().width >= 120;
    let columns = Layout::horizontal([
        Constraint::Percentage(if detail && wide { 48 } else { 100 }),
        Constraint::Min(0),
    ])
    .split(rows[0]);
    let list_area = if detail && !wide {
        Rect::default()
    } else {
        columns[0]
    };
    if list_area.width > 0 {
        match app.section {
            Section::Board => board::draw(frame, app, list_area, palette),
            Section::Projects => projects::draw(frame, app, list_area, palette),
            Section::Reports | Section::Commander => {
                analytics_view::draw(frame, app, list_area, palette)
            }
            Section::Connection => connection(frame, app, list_area, palette),
            Section::Config => config_view::draw(frame, app, list_area, palette),
        }
    }
    if detail {
        inspector(frame, app, if wide { columns[1] } else { rows[0] }, palette);
    }
    toolbar(
        frame,
        app,
        rows[1],
        vec![
            ("[Menu]".into(), Action::Menu),
            ("[Refresh]".into(), Action::Refresh),
            ("[Filters]".into(), Action::Filter),
            ("[Help]".into(), Action::Help),
            ("[Quit]".into(), Action::Quit),
        ],
        palette,
    );
    app.hits.push(HitTarget {
        area: areas.menu,
        action: Action::Menu,
    });
    if app.navigation {
        shell.draw_navigation(frame, areas.navigation, palette);
        if !wide {
            app.hits.retain(|hit| hit.action == Action::Menu);
        }
        for (index, section) in Section::ALL.into_iter().enumerate() {
            let area = Rect::new(
                areas.navigation.x,
                areas.navigation.y + index as u16,
                areas.navigation.width.saturating_sub(1),
                1,
            );
            app.hits.push(HitTarget {
                area,
                action: Action::Navigate(section),
            });
        }
    }
    if app.help {
        let area = centered(frame.area(), 90, 21);
        frame.render_widget(Clear, area);
        frame.render_widget(Paragraph::new("Formation is read-only except explicit remote Config actions.\n\nLeft/Right: change board lane. Up/Down or j/k: select or scroll.\nEnter: open. Esc: close detail or dialog.\nPage Up/Down: previous/next server page. Home/End: first/last row.\nTab/Shift-Tab: visible controls. /: filters or Project search.\nCtrl-P: actions. m: navigation. r: refresh/reconnect. q: quit.\n\nTask: h history, b payload, v revision, c current, l links.\nHistory: [ / ] select entry; Up/Down scroll its body.\nPage Up/Down changes history page; Esc returns from a reference.\n\nConfig: e edits, v reviews, a applies/retries, r reads back.\nConnection: e edits endpoint/profile/theme/mouse/motion; s saves.\nCtrl-Z restores the shell before suspension.\n\nEsc closes Help.").style(palette.base()).block(Block::bordered().title("Keys")),area);
        app.hits.clear();
        app.hits.push(HitTarget {
            area,
            action: Action::Back,
        });
    } else if let Some(index) = app.palette {
        let commands = commands();
        let area = centered(frame.area(), 52, commands.len() as u16 + 2);
        frame.render_widget(Clear, area);
        let list = List::new(commands.iter().map(|(label, _)| ListItem::new(*label)))
            .style(palette.base())
            .highlight_style(palette.selected())
            .block(Block::bordered().title("Actions"));
        let mut state = ListState::default().with_selected(Some(index));
        frame.render_stateful_widget(list, area, &mut state);
        app.hits.clear();
        for (index, (_, action)) in commands.into_iter().enumerate() {
            app.hits.push(HitTarget {
                area: Rect::new(
                    area.x + 1,
                    area.y + 1 + index as u16,
                    area.width.saturating_sub(2),
                    1,
                ),
                action,
            });
        }
    } else if app.task_links.is_some() {
        task::links(frame, app, palette);
    } else if let Some(form) = &app.form {
        let area = centered(frame.area(), 88, (form.fields.len() as u16 * 2 + 5).min(28));
        let hits = form.draw(frame, area, palette);
        app.hits = hits
            .into_iter()
            .map(|hit| HitTarget {
                area: hit.area,
                action: Action::Edit(hit.action),
            })
            .collect();
    }
    if app
        .keyboard_focus
        .as_ref()
        .is_some_and(|focus| !app.hits.iter().any(|hit| &hit.action == focus))
    {
        app.keyboard_focus = None;
    }
}
fn centered(area: Rect, width: u16, height: u16) -> Rect {
    let (width, height) = (width.min(area.width), height.min(area.height));
    Rect::new(
        area.x + (area.width - width) / 2,
        area.y + (area.height - height) / 2,
        width,
        height,
    )
}

mod analytics_view;
mod board;
mod config_view;
mod detail;
mod projects;
mod task;
use detail::{connection, inspector};
