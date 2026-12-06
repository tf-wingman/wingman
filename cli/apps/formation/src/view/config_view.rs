//! Formation Config exposes dispatch edits and keeps deployment credentials redacted.

use super::*;
use crate::config::KEY;

pub(super) fn draw(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(2),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let state = &app.configuration;
    let version = state
        .version
        .as_ref()
        .map(|version| {
            format!(
                "Revision {} · observed {}",
                version.data.revision, version.data.observed_at
            )
        })
        .unwrap_or_else(|| "Config not observed".into());
    frame.render_widget(
        Paragraph::new(format!(
            "Formation Config\n{}",
            cell(&version, area.width.into())
        ))
        .style(palette.base().fg(palette.muted)),
        rows[0],
    );
    let mut text = format!(
        "Endpoint: {}\nTarget: Formation {}\n\n",
        app.client
            .as_ref()
            .map(|client| client.base.as_str())
            .unwrap_or("Disconnected"),
        state.target.as_deref().unwrap_or("Unknown")
    );
    if let Some(error) = &app.error {
        text.push_str(&format!("{error}\n\n"));
    }
    if let Some(error) = &state.error {
        text.push_str(&format!("{error}\n\n"));
    }
    if !state.status.is_empty() {
        text.push_str(&format!("{}\n\n", state.status));
    }
    if state.loading {
        text.push_str("Reading Config… last observed values retained\n\n");
    }
    if let Some(review) = &state.review {
        text.push_str(&format!("Review Config change\nEndpoint: {}\nTarget: {}\nExpected revision: {}\n\nChanged key: {KEY}\nProposed: {} turns\n\nApply writes only this key at this revision.\n", review.command.client.base, review.command.body["target"], review.revision, review.value));
        if let Some(setting) = state.setting() {
            text.push_str(&format!(
                "Effective before change: {}\nPending before change: {}\n",
                setting.effective, setting.pending
            ));
        }
    } else if let Some(version) = &state.version {
        for setting in &version.data.settings {
            text.push_str(&format!("{} ({})\n", setting.label, setting.key));
            if setting.kind == "secret" || setting.configured.is_some() {
                text.push_str(if setting.configured == Some(true) {
                    "Configured · read-only\n\n"
                } else {
                    "Unset · read-only\n\n"
                });
                continue;
            }
            text.push_str(&format!(
                "Effective: {}{}\nPending: {}\nDefault: {}\n{}{}\n",
                setting.effective,
                setting
                    .unit
                    .as_ref()
                    .map(|unit| format!(" {unit}"))
                    .unwrap_or_default(),
                if setting.pending.is_null() {
                    "None".into()
                } else {
                    setting.pending.to_string()
                },
                setting.default_value,
                if setting.mutable {
                    "Editable"
                } else {
                    "Read-only"
                },
                if setting.restart_required {
                    " · restart required"
                } else {
                    ""
                }
            ));
            if setting.key == KEY
                && let Some(draft) = &state.draft
            {
                text.push_str(&format!("Draft: {draft} turns\n"));
            }
            text.push('\n');
        }
    }
    if let Some(pending) = &state.pending {
        text.push_str(&format!("Original command target: {}\nOriginal endpoint: {}\nExpected revision: {}\nRetry preserves the original request and command identity.\n", pending.command.body["target"], pending.command.client.base, pending.revision));
    }
    app.detail_area = rows[1];
    detail::render_reader(
        frame,
        app,
        rows[1],
        &text,
        "Config · e Edit · v Review · a Apply",
        palette,
    );
    let state = &app.configuration;
    let controls = if state.busy {
        vec![]
    } else if state.pending.is_some() {
        vec![("[a Retry same command]".into(), Action::ConfigApply)]
    } else if state.awaiting_readback() {
        vec![("[r Refresh readback]".into(), Action::Refresh)]
    } else if state.review.is_some() {
        vec![
            ("[Back]".into(), Action::ConfigBack),
            ("[a Apply]".into(), Action::ConfigApply),
            ("[r Refresh]".into(), Action::Refresh),
        ]
    } else {
        vec![
            ("[e Edit]".into(), Action::ConfigEdit),
            ("[v Review]".into(), Action::ConfigReview),
            ("[Discard]".into(), Action::ConfigDiscard),
            ("[r Refresh]".into(), Action::Refresh),
        ]
    };
    toolbar(frame, app, rows[2], controls, palette);
}
