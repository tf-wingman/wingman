//! One selected history entry is readable at every terminal width.

use super::*;
use crate::model::{EntryPayload, HistoryEntry};

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let referenced = !app.task_history.references.is_empty();
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(2),
        Constraint::Length(if referenced { 0 } else { 5 }),
        Constraint::Length(1),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    toolbar(
        frame,
        app,
        rows[0],
        vec![
            ("[Back]".into(), Action::Back),
            ("[b Payload]".into(), Action::TaskPayload),
            ("[v Revision]".into(), Action::TaskRevision),
            ("[c Current]".into(), Action::TaskCurrent),
        ],
        palette,
    );
    let Some(Detail::Task(task)) = &app.detail else {
        return;
    };
    let status = format!(
        "Task {} · {} · revision {}",
        task.id,
        task.status.label(),
        task.sequence
    );
    let note = app
        .task_history
        .error
        .as_ref()
        .or(app.task_history.reference_error.as_ref())
        .or(app.task_history.head_error.as_ref())
        .cloned()
        .unwrap_or_else(|| {
            format!(
                "Latest {} · {} new entries{}{}",
                app.task_history.highest,
                app.task_history.incoming(),
                if app.task_history.loading {
                    " · loading history"
                } else {
                    ""
                },
                if app.task_history.finding {
                    " · finding reference"
                } else {
                    ""
                }
            )
        });
    frame.render_widget(
        Paragraph::new(format!(
            "{}\n{}",
            cell(&status, rows[1].width.into()),
            cell(&note, rows[1].width.into())
        ))
        .style(palette.base().fg(palette.muted)),
        rows[1],
    );
    if !referenced {
        let block = Block::bordered()
            .title("History · [ / ] entry")
            .style(palette.base());
        let inner = block.inner(rows[2]);
        frame.render_widget(block, rows[2]);
        app.history_area = inner;
        if let Some(window) = &app.task_history.window {
            let items = window.items.iter().map(|entry| {
                ListItem::new(cell(
                    &format!(
                        "{} · {} · {}{}",
                        entry.sequence,
                        words(&entry.kind),
                        author(entry, task),
                        entry
                            .role
                            .map(|role| format!(" · {}", role.label()))
                            .unwrap_or_default()
                    ),
                    inner.width.saturating_sub(2).into(),
                ))
            });
            let selected = app
                .keyboard_focus
                .as_ref()
                .and_then(|action| {
                    window
                        .items
                        .iter()
                        .position(|entry| *action == Action::Entry(entry.id.clone()))
                })
                .unwrap_or(app.task_history.selected);
            let mut selection =
                ListState::default().with_selected((!window.items.is_empty()).then_some(selected));
            frame.render_stateful_widget(
                List::new(items)
                    .style(palette.base())
                    .highlight_style(palette.selected())
                    .highlight_symbol("› "),
                inner,
                &mut selection,
            );
            for (index, entry) in window
                .items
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
                    action: Action::Entry(entry.id.clone()),
                });
            }
        }
    }
    let mut pages = vec![];
    if app.task_history.can_previous() {
        pages.push((
            format!("[{}]", app.task_history.previous_label()),
            Action::HistoryPrevious,
        ));
    }
    if app
        .task_history
        .window
        .as_ref()
        .is_some_and(|window| window.next_cursor.is_some())
    {
        pages.push(("[Newer page]".into(), Action::HistoryNext));
    }
    if pages.is_empty() {
        pages.push(("[r Refresh history]".into(), Action::Refresh));
    }
    toolbar(frame, app, rows[3], pages, palette);
    let Some(Detail::Task(task)) = &app.detail else {
        return;
    };
    let entry = app.task_history.displayed_entry();
    let title = entry
        .map(|entry| {
            format!(
                "{}Entry {} · {}",
                if referenced { "Referenced " } else { "" },
                entry.sequence,
                words(&entry.kind)
            )
        })
        .unwrap_or_else(|| "History entry".into());
    let text = entry
        .map(|entry| entry_text(entry, task))
        .unwrap_or_else(|| {
            app.task_history.error.clone().unwrap_or_else(|| {
                if app.task_history.loading {
                    "Loading history…".into()
                } else {
                    "No entries in this revision.".into()
                }
            })
        });
    let block = Block::bordered()
        .title(cell(&title, rows[4].width.saturating_sub(2).into()))
        .style(palette.base());
    let inner = block.inner(rows[4]);
    frame.render_widget(block, rows[4]);
    app.detail_area = rows[4];
    let reader = if let Some(reference) = app.task_history.references.last_mut() {
        &mut reference.reader
    } else {
        &mut app.task_history.reader
    };
    reader.set(&text, inner.width.into());
    let visible = reader
        .visible(inner.height.into())
        .collect::<Vec<_>>()
        .join("\n");
    frame.render_widget(Paragraph::new(visible).style(palette.base()), inner);
    let mut controls = vec![("[l Links]".into(), Action::TaskLinks)];
    if !referenced {
        controls.push(("[[ Previous entry]".into(), Action::EntryPrevious));
        controls.push(("[] Next entry]".into(), Action::EntryNext));
    }
    toolbar(frame, app, rows[5], controls, palette);
}

pub(super) fn links(frame: &mut Frame, app: &mut App, palette: Palette) {
    let Some((links, index)) = &app.task_links else {
        return;
    };
    let area = centered(
        frame.area(),
        100,
        (links.len() as u16 + 2).min(frame.area().height),
    );
    frame.render_widget(Clear, area);
    let block = Block::bordered()
        .title("Task links · Esc Back")
        .style(palette.base());
    let inner = block.inner(area);
    let items = links
        .iter()
        .map(|(text, _)| ListItem::new(cell(text, inner.width.saturating_sub(2).into())));
    let mut state = ListState::default().with_selected(Some(*index));
    frame.render_stateful_widget(
        List::new(items)
            .block(block)
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› "),
        area,
        &mut state,
    );
    app.hits.clear();
    for (offset, _) in links
        .iter()
        .enumerate()
        .skip(state.offset())
        .take(inner.height.into())
    {
        app.hits.push(HitTarget {
            area: Rect::new(
                inner.x,
                inner.y + (offset - state.offset()) as u16,
                inner.width,
                1,
            ),
            action: Action::TaskLink(offset),
        });
    }
}
fn words(value: &str) -> String {
    value
        .split('_')
        .map(|word| {
            let mut chars = word.chars();
            chars
                .next()
                .map(|first| first.to_uppercase().chain(chars).collect())
                .unwrap_or_default()
        })
        .collect::<Vec<String>>()
        .join(" ")
}
fn author(entry: &HistoryEntry, task: &Task) -> String {
    if entry.actor.kind == "agent" {
        task.roles
            .values()
            .flatten()
            .find(|assignment| Some(&assignment.agent.id) == entry.actor.id.as_ref())
            .map(|assignment| label(&assignment.agent).into())
            .or_else(|| entry.actor.id.clone())
            .unwrap_or_else(|| "Unknown agent".into())
    } else if entry.actor.kind == "commander" {
        "Commander".into()
    } else {
        words(&entry.actor.kind)
    }
}
pub fn entry_text(entry: &HistoryEntry, task: &Task) -> String {
    let mut text = format!(
        "Entry {} · {}\nAuthor: {}{}\nActor: {} {}\nUTC: {}\nStatus: {}{}\n\n",
        entry.sequence,
        words(&entry.kind),
        author(entry, task),
        entry
            .role
            .map(|role| format!(" · {}", role.label()))
            .unwrap_or_default(),
        entry.actor.kind,
        entry.actor.id.as_deref().unwrap_or(""),
        entry.at,
        entry
            .from_status
            .map(|status| format!("{} → ", status.label()))
            .unwrap_or_default(),
        entry.to_status.label()
    );
    let attachments = match &entry.payload {
        EntryPayload::Initial(payload) => {
            text.push_str(&format!("{}\n{}\n", payload.title, payload.description));
            &payload.attachments
        }
        EntryPayload::Appendage {
            comment,
            attachments,
        } => {
            text.push_str(comment);
            text.push('\n');
            attachments
        }
    };
    if !attachments.is_empty() {
        text.push_str("\nAttachments:\n");
        for file in attachments {
            text.push_str(&format!("{} · {}\n", file.filename, file.hash));
        }
    }
    if let Some(amendment) = &entry.amendment {
        text.push_str(&format!(
            "\nScope amendment:\n{}\n",
            serde_json::to_string_pretty(amendment).unwrap_or_default()
        ));
    }
    if let Some(reference) = &entry.conversation_ref {
        text.push_str(&format!(
            "\nConversation: {}\nConversation entry: {}\n",
            reference.conversation_id, reference.entry_id
        ));
    }
    if !entry.links.is_empty() {
        text.push_str("\nReferences (l Links):\n");
        for (kind, id) in &entry.links {
            text.push_str(&format!("{kind}: {id}\n"));
        }
    }
    text
}
