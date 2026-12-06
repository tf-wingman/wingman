//! Project directories and board selection.

use super::*;

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let caption = app
        .projects
        .page
        .as_ref()
        .map(|page| {
            format!(
                "{} loaded · Snapshot {}{}",
                page.items.len(),
                page.as_of,
                if app.projects.loading {
                    " · refreshing"
                } else {
                    ""
                }
            )
        })
        .unwrap_or_else(|| "Loading Projects…".into());
    frame.render_widget(
        Paragraph::new(format!(
            "{}\nSearch: {}",
            cell(&caption, area.width.into()),
            cell(
                if app.projects.query.is_empty() {
                    "All Projects"
                } else {
                    &app.projects.query
                },
                area.width.saturating_sub(8).into()
            )
        ))
        .style(palette.base().fg(palette.muted)),
        rows[0],
    );
    let block = Block::bordered().title("Projects").style(palette.base());
    let inner = block.inner(rows[1]);
    frame.render_widget(block, rows[1]);
    app.projects_area = inner;
    if let Some(page) = &app.projects.page {
        let items = page.items.iter().map(|row| {
            ListItem::new(vec![
                Line::raw(cell(
                    &format!("{} · {} Tasks", row.name, row.task_count),
                    inner.width.saturating_sub(2).into(),
                )),
                Line::raw(cell(
                    &format!("PM: {}", label(&row.project_manager)),
                    inner.width.saturating_sub(2).into(),
                )),
                Line::raw(cell(&row.workspace, inner.width.saturating_sub(2).into())),
            ])
        });
        let selected = app
            .keyboard_focus
            .as_ref()
            .and_then(|action| {
                page.items
                    .iter()
                    .position(|row| *action == Action::Project(row.id.clone()))
            })
            .unwrap_or(app.projects.selected);
        let mut state =
            ListState::default().with_selected((!page.items.is_empty()).then_some(selected));
        frame.render_stateful_widget(
            List::new(items)
                .style(palette.base())
                .highlight_style(palette.selected())
                .highlight_symbol("› "),
            inner,
            &mut state,
        );
        if page.items.is_empty() {
            frame.render_widget(
                Paragraph::new(if app.projects.query.is_empty() {
                    "No Projects."
                } else {
                    "No matching Projects."
                })
                .style(palette.base().fg(palette.muted)),
                inner,
            );
        }
        let mut y = inner.y;
        for row in page.items.iter().skip(state.offset()) {
            if y >= inner.bottom() {
                break;
            }
            app.hits.push(HitTarget {
                area: Rect::new(inner.x, y, inner.width, 3.min(inner.bottom() - y)),
                action: Action::Project(row.id.clone()),
            });
            y = y.saturating_add(3);
        }
    }
    let mut controls = vec![("[Search]".into(), Action::Filter)];
    if app.projects.can_previous() {
        controls.push((
            format!("[{}]", app.projects.previous_label()),
            Action::Previous,
        ));
    }
    if app
        .projects
        .page
        .as_ref()
        .is_some_and(|page| page.next_cursor.is_some())
    {
        controls.push(("[Next page]".into(), Action::Next));
    }
    if let Some(row) = app.projects.current() {
        controls.push((
            "[Project board]".into(),
            Action::ProjectBoard(row.id.clone()),
        ));
    }
    toolbar(frame, app, rows[2], controls, palette);
}
