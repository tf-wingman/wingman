//! Snapshot lanes and stable Task hit targets.

use super::*;

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Length(1),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let caption = app
        .board
        .board
        .as_ref()
        .map(|board| {
            format!(
                "{} Tasks · Snapshot {}{}",
                board.lanes.iter().map(|lane| lane.total).sum::<u64>(),
                board.as_of,
                if app.board.loading {
                    " · refreshing"
                } else {
                    ""
                }
            )
        })
        .unwrap_or_else(|| {
            if app.board.loading {
                "Loading board…".into()
            } else {
                "Connect to Formation to read its board.".into()
            }
        });
    let filter = if app.board.filters.is_empty() {
        "All projects".into()
    } else {
        app.board
            .filters
            .iter()
            .map(|(key, value)| format!("{key}={value}"))
            .collect::<Vec<_>>()
            .join(" · ")
    };
    frame.render_widget(
        Paragraph::new(format!(
            "{}\n{}",
            cell(&caption, area.width.into()),
            cell(&filter, area.width.into())
        ))
        .style(palette.base().fg(palette.muted)),
        rows[0],
    );
    let tabs = Layout::horizontal(vec![Constraint::Ratio(1, 6); 6]).split(rows[1]);
    for (lane, tab) in LaneCode::ALL.into_iter().zip(tabs.iter()) {
        let total = app
            .board
            .board
            .as_ref()
            .and_then(|board| board.lanes.iter().find(|row| row.code == lane))
            .map(|lane| lane.total.to_string())
            .unwrap_or_else(|| "—".into());
        let text = format!("{} {}", lane.label(), total);
        let action = Action::Lane(lane);
        let style = if app.board.lane == lane || app.keyboard_focus.as_ref() == Some(&action) {
            palette.selected()
        } else {
            palette.base().fg(palette.accent)
        };
        frame.render_widget(
            Paragraph::new(cell(&text, tab.width.into())).style(style),
            *tab,
        );
        app.hits.push(HitTarget { area: *tab, action });
    }
    let count = if frame.area().width < 120 {
        1
    } else {
        (usize::from(rows[2].width) / 28).clamp(1, 6)
    };
    let active = LaneCode::ALL
        .iter()
        .position(|lane| *lane == app.board.lane)
        .unwrap();
    let first = active.saturating_sub(count - 1).min(6 - count);
    let columns =
        Layout::horizontal(vec![Constraint::Ratio(1, count as u32); count]).split(rows[2]);
    for (lane, area) in LaneCode::ALL
        .into_iter()
        .skip(first)
        .take(count)
        .zip(columns.iter())
    {
        let block = Block::bordered()
            .title(lane.label())
            .style(palette.base())
            .border_style(palette.base().fg(if lane == app.board.lane {
                palette.accent
            } else {
                palette.border
            }));
        let inner = block.inner(*area);
        frame.render_widget(block, *area);
        app.list_areas.push((lane, inner));
        let Some(page) = app.board.pages.get(&lane) else {
            frame.render_widget(Paragraph::new("Loading…").style(palette.base()), inner);
            continue;
        };
        let selected = page.items.iter().position(|row| {
            app.keyboard_focus.as_ref() == Some(&Action::Task(row.id.clone()))
                || (lane == app.board.lane && Some(&row.id) == app.board.selected_id.as_ref())
        });
        let items = page.items.iter().map(|row| {
            let worker = row
                .active_role
                .map(|role| {
                    format!(
                        "{} · {}",
                        role.label(),
                        row.active_agent
                            .as_ref()
                            .map(label)
                            .unwrap_or("Unknown agent")
                    )
                })
                .or_else(|| {
                    row.prior_phase
                        .map(|phase| format!("Saved phase · {}", phase.label()))
                })
                .unwrap_or_else(|| label(&row.project).into());
            ListItem::new(vec![
                Line::raw(cell(&row.title, inner.width.saturating_sub(2).into())),
                Line::raw(cell(
                    row.status.label(),
                    inner.width.saturating_sub(2).into(),
                )),
                Line::raw(cell(&worker, inner.width.saturating_sub(2).into())),
                Line::raw(cell(
                    &format!(
                        "{} · {}",
                        row.id
                            .get(row.id.len().saturating_sub(8)..)
                            .unwrap_or(&row.id),
                        row.last_change_at
                    ),
                    inner.width.saturating_sub(2).into(),
                )),
            ])
        });
        let list = List::new(items)
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› ");
        let mut state = ListState::default().with_selected(selected);
        frame.render_stateful_widget(list, inner, &mut state);
        if page.items.is_empty() {
            frame.render_widget(
                Paragraph::new("No Tasks").style(palette.base().fg(palette.muted)),
                inner,
            );
        }
        let mut y = inner.y;
        for row in page.items.iter().skip(state.offset()) {
            if y >= inner.bottom() {
                break;
            }
            app.hits.push(HitTarget {
                area: Rect::new(inner.x, y, inner.width, 4.min(inner.bottom() - y)),
                action: Action::Task(row.id.clone()),
            });
            y = y.saturating_add(4);
        }
    }
    let mut controls = vec![("[All projects]".into(), Action::AllProjects)];
    if app.board.can_previous() {
        controls.push((
            format!("[{}]", app.board.previous_label()),
            Action::Previous,
        ));
    }
    if app
        .board
        .pages
        .get(&app.board.lane)
        .is_some_and(|page| page.next_cursor.is_some())
    {
        controls.push(("[Next page]".into(), Action::Next));
    }
    toolbar(frame, app, rows[3], controls, palette);
}
