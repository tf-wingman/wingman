//! Numeric chart rows remain selectable without relying on color or bar height.

use super::*;
use crate::analytics::{Kind, elapsed};

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let mut caption = match app.analytics.kind {
        Kind::Reports => app.analytics.report.as_ref().map(|report| {
            let mut lines = vec![
                "Reports · Daily Done and current status".into(),
                format!("Observed: {}", report.as_of),
                format!("Snapshot: {}", report.snapshot),
                format!(
                    "UTC window: {} inclusive → {} exclusive",
                    report.from_date, report.until_date
                ),
                format!(
                    "Done cohort: {} Tasks · Median elapsed: {}",
                    report.cohort_size,
                    elapsed(report.median_elapsed.value, &report.median_elapsed.unit)
                ),
            ];
            if report.cohort_size == 0 {
                lines.push("No Tasks reached Done in this range.".into());
            } else {
                lines.push("Elapsed time includes pauses, from creation to Done.".into());
            }
            lines.push("Current status counts are independent of completion dates.".into());
            lines
        }),
        Kind::Commander => app.analytics.commander.as_ref().map(|view| {
            vec![
                "Commander · Formation service totals".into(),
                format!("Observed: {}", view.as_of),
                "Daily Done · UTC calendar days · 7-day completion window".into(),
            ]
        }),
    }
    .unwrap_or_else(|| {
        vec![format!(
            "{} · No observation yet",
            if app.section == Section::Reports {
                "Reports"
            } else {
                "Commander"
            }
        )]
    });
    if let Some(error) = &app.analytics.error {
        caption.push(format!("{error} · r Retry; last observation retained"));
    } else if app.analytics.loading {
        caption.push("Refreshing…".into());
    } else {
        caption.push(String::new());
    }
    let parts = Layout::vertical([
        Constraint::Length(caption.len() as u16),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    frame.render_widget(
        Paragraph::new(
            caption
                .iter()
                .map(|line| cell(line, parts[0].width.into()))
                .collect::<Vec<_>>()
                .join("\n"),
        )
        .style(palette.base().fg(palette.muted)),
        parts[0],
    );
    let block = Block::bordered()
        .title("Count · bar · state · Enter to inspect")
        .style(palette.base());
    let inner = block.inner(parts[1]);
    frame.render_widget(block, parts[1]);
    app.analytics_area = inner;
    let rows = app.analytics.rows();
    let selected = rows
        .iter()
        .position(|row| {
            app.keyboard_focus.as_ref()
                == Some(&Action::ChartOpen(row.key.clone(), app.analytics.version))
        })
        .or_else(|| {
            rows.iter()
                .position(|row| Some(&row.key) == app.analytics.selected.as_ref())
        });
    let label_width = usize::from(inner.width.saturating_sub(27)).min(29);
    let value_width = usize::from(inner.width)
        .saturating_sub(label_width + 1)
        .min(27);
    let bar_width = usize::from(inner.width)
        .saturating_sub(label_width + value_width + 3)
        .min(48);
    let items = rows.iter().map(|row| {
        let group = row.key.split(':').next();
        let maximum = rows
            .iter()
            .filter(|other| other.key.split(':').next() == group && other.unit == row.unit)
            .filter_map(|other| other.value)
            .fold(1.0, f64::max);
        let value = row.value.filter(|value| value.is_finite());
        let text = value
            .map(|value| {
                if value.fract() == 0.0 {
                    format!("{value:.0}")
                } else {
                    value.to_string()
                }
            })
            .unwrap_or_else(|| "Unknown".into());
        let count = value
            .map_or(0, |value| {
                ((value.max(0.0) / maximum) * bar_width as f64).ceil() as usize
            })
            .min(bar_width);
        let bar = if value.is_none() {
            "?".into()
        } else if count == 0 {
            "·".into()
        } else {
            "█".repeat(count)
        };
        let label = cell(&row.label, label_width);
        let value = cell(&format!("{text} {} · {}", row.unit, row.state), value_width);
        let label_pad = " ".repeat(label_width.saturating_sub(Line::raw(label.clone()).width()));
        let value_pad = " ".repeat(value_width.saturating_sub(Line::raw(value.clone()).width()));
        ListItem::new(format!("{label}{label_pad} {value}{value_pad} {bar}"))
    });
    let mut selection = ListState::default().with_selected(selected);
    frame.render_stateful_widget(
        List::new(items)
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› "),
        inner,
        &mut selection,
    );
    for (index, row) in rows
        .iter()
        .enumerate()
        .skip(selection.offset())
        .take(inner.height.into())
    {
        app.hits.push(HitTarget {
            area: Rect::new(
                inner.x,
                inner.y + (index - selection.offset()) as u16,
                inner.width,
                1,
            ),
            action: Action::ChartOpen(row.key.clone(), app.analytics.version),
        });
    }
    let mut controls = vec![
        ("[r Refresh]".into(), Action::Refresh),
        ("[Open selected]".into(), Action::Open),
    ];
    if app.section == Section::Reports {
        controls.insert(0, ("[/ Report filters]".into(), Action::Filter));
    }
    toolbar(frame, app, parts[2], controls, palette);
}
