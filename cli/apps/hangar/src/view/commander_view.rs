use super::*;
use crate::commander::{absolute, coverage, details, metric, sparkline};
use ratatui::widgets::Wrap;

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Length(1),
        Constraint::Length(if app.error.is_some() { 3 } else { 0 }),
        Constraint::Length(2),
        Constraint::Length(3),
        Constraint::Length(2),
        Constraint::Min(1),
    ])
    .split(area);
    let heading = format!(
        "Commander\nObserved: {}",
        app.commander
            .as_ref()
            .map(|view| view.as_of.as_str())
            .unwrap_or("Not observed")
    );
    frame.render_widget(Paragraph::new(heading).style(palette.base()), rows[0]);
    toolbar(
        frame,
        app,
        rows[1],
        vec![("[r Refresh]", Action::Refresh)],
        palette,
    );
    if let Some(error) = &app.error {
        frame.render_widget(
            Paragraph::new(wingman_terminal::text::inert(&format!(
                "{error}\nLast timestamped view retained · r Retry"
            )))
            .wrap(Wrap { trim: false })
            .style(palette.base().fg(palette.bad)),
            rows[2],
        );
    }
    let Some(view) = app.commander.clone() else {
        frame.render_widget(
            Paragraph::new(if app.loading {
                "Loading Commander…"
            } else {
                "Commander is unavailable · r Retry"
            })
            .style(palette.base()),
            rows[3],
        );
        return;
    };
    let columns =
        Layout::horizontal([Constraint::Percentage(50), Constraint::Min(0)]).split(rows[3]);
    for ((code, label), area) in [
        ("agent_count", "Registered agents"),
        ("reachable_node_count", "Reachable nodes"),
    ]
    .into_iter()
    .zip(columns.iter())
    {
        let item = metric(&view, code);
        let text = format!(
            "{}: {}{}",
            label,
            absolute(item.and_then(|metric| metric.value)),
            if item.is_some_and(|metric| metric.drill_down.is_some()) {
                " [Open]"
            } else {
                ""
            }
        );
        if item.is_some_and(|metric| metric.drill_down.is_some()) {
            button(
                frame,
                app,
                Rect::new(area.x, area.y, area.width, 1),
                &text,
                Action::MetricDrill(code.into()),
                palette,
            );
        } else {
            frame.render_widget(
                Paragraph::new(cell(&text, area.width.into())).style(palette.base()),
                *area,
            );
        }
        frame.render_widget(
            Paragraph::new(
                item.map(|metric| metric.state.as_str())
                    .unwrap_or("Unknown"),
            )
            .style(palette.base().fg(palette.muted)),
            Rect::new(area.x, area.y + 1, area.width, 1),
        );
    }
    let total = metric(&view, "total_tokens_7d");
    let text = format!(
        "Reported tokens · 7 days: {}{}\n{}\nInput: {} · Output: {}",
        absolute(total.and_then(|metric| metric.value)),
        if total.is_some_and(|metric| metric.drill_down.is_some()) {
            " [Open]"
        } else {
            ""
        },
        coverage(total),
        absolute(metric(&view, "input_tokens_7d").and_then(|metric| metric.value)),
        absolute(metric(&view, "output_tokens_7d").and_then(|metric| metric.value))
    );
    frame.render_widget(
        Paragraph::new(cell_lines(&text, rows[4].width)).style(palette.base().fg(palette.accent)),
        rows[4],
    );
    if total.is_some_and(|metric| metric.drill_down.is_some()) {
        app.hits.push(HitTarget {
            area: Rect::new(rows[4].x, rows[4].y, rows[4].width, 1),
            action: Action::MetricDrill("total_tokens_7d".into()),
        });
    }
    let graph = if view.daily.is_empty() {
        "Daily measurements unavailable".into()
    } else {
        format!(
            "Daily total (UTC): {}\n_ measured zero · ? unknown · bars use reported tokens",
            sparkline(&view)
        )
    };
    frame.render_widget(
        Paragraph::new(cell_lines(&graph, rows[5].width)).style(palette.base()),
        rows[5],
    );
    app.detail_area = rows[6];
    reader(
        frame,
        &mut app.detail_reader,
        &details(&view),
        rows[6],
        "Token detail · j/k scroll · Home/End",
        palette,
    );
}

fn cell_lines(text: &str, width: u16) -> String {
    text.lines()
        .map(|line| cell(line, width.into()))
        .collect::<Vec<_>>()
        .join("\n")
}
