//! Read surfaces render remote strings as inert, bounded terminal content.

use crate::app::{Action, App};

mod catalog_view;
use crate::membership::{self, Probe};
use crate::model::{Record, reference};
use ratatui::{
    Frame,
    layout::{Constraint, Layout, Rect},
    widgets::{Block, Borders, Clear, List, ListItem, ListState, Paragraph},
};
use wingman_terminal::{
    reader::Reader,
    shell::{HitTarget, Shell},
    text::cell,
    theme::Palette,
};

pub const NAVIGATION: [&str; 8] = [
    "Nodes",
    "Instances",
    "Groups",
    "Harnesses",
    "Conversations",
    "Config",
    "Commander",
    "Connection",
];
pub const COMMANDS: [(&str, Action); 12] = [
    ("Nodes", Action::Navigate(0)),
    ("Instances", Action::Navigate(1)),
    ("Groups", Action::Navigate(2)),
    ("Harnesses", Action::Navigate(3)),
    ("Conversations", Action::Navigate(4)),
    ("Config", Action::Navigate(5)),
    ("Commander", Action::Navigate(6)),
    ("Connection", Action::Navigate(7)),
    ("Filters", Action::Filter),
    ("Refresh / reconnect", Action::Refresh),
    ("Help", Action::Help),
    ("Quit", Action::Quit),
];

pub fn button(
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
    frame.render_widget(
        Paragraph::new(cell(text, area.width.into())).style(palette.base().fg(palette.accent)),
        area,
    );
    app.hits.push(HitTarget { area, action });
}

fn toolbar(
    frame: &mut Frame,
    app: &mut App,
    area: Rect,
    controls: Vec<(&str, Action)>,
    palette: Palette,
) {
    if controls.is_empty() {
        return;
    }
    let constraints = vec![Constraint::Ratio(1, controls.len() as u32); controls.len()];
    let columns = Layout::horizontal(constraints).split(area);
    for ((label, action), column) in controls.into_iter().zip(columns.iter()) {
        button(frame, app, *column, label, action, palette);
    }
}

fn reader(
    frame: &mut Frame,
    state: &mut Reader,
    text: &str,
    area: Rect,
    title: &str,
    palette: Palette,
) {
    let block = Block::bordered()
        .title(cell(title, area.width.saturating_sub(2).into()))
        .style(palette.base())
        .border_style(palette.base().fg(palette.border));
    let inner = block.inner(area);
    frame.render_widget(block, area);
    state.set(text, inner.width.into());
    let visible = state
        .visible(inner.height.into())
        .collect::<Vec<_>>()
        .join("\n");
    frame.render_widget(Paragraph::new(visible).style(palette.base()), inner);
}

pub fn draw(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.hits.clear();
    app.list_area = Rect::default();
    app.detail_area = Rect::default();
    let deployment = app
        .meta
        .as_ref()
        .map(|meta| reference(&meta.deployment))
        .unwrap_or("Disconnected")
        .to_owned();
    let status = app.error.as_deref().unwrap_or(&app.status).to_owned();
    let shell = Shell {
        title: "Hangar",
        deployment: &deployment,
        navigation: &NAVIGATION,
        selected: if app.navigation {
            app.nav_selected
        } else {
            app.section
        },
        navigation_open: app.navigation,
        status: &status,
    };
    let areas = shell.draw(frame, palette);
    app.hits.push(HitTarget {
        area: areas.menu,
        action: Action::Menu,
    });
    frame.render_widget(Clear, areas.footer);
    frame.render_widget(Block::new().style(palette.base()), areas.footer);
    let footer = Layout::horizontal([
        Constraint::Min(0),
        Constraint::Length(10),
        Constraint::Length(7),
        Constraint::Length(7),
    ])
    .split(areas.footer);
    frame.render_widget(
        Paragraph::new(cell(&status, footer[0].width.into()))
            .style(palette.base().fg(palette.muted)),
        footer[0],
    );
    for (area, label, action) in [
        (footer[1], "[Actions]", Action::Actions),
        (footer[2], "[Help]", Action::Help),
        (footer[3], "[Quit]", Action::Quit),
    ] {
        button(frame, app, area, label, action, palette);
    }
    if app.reading {
        transcript(frame, app, areas.body, palette);
    } else if app.collection().is_some() {
        directory(frame, app, areas.body, palette);
    } else {
        operator(frame, app, areas.body, palette);
    }

    if app.navigation {
        if frame.area().width < 120 {
            app.hits.retain(|hit| hit.action == Action::Menu);
        }
        shell.draw_navigation(frame, areas.navigation, palette);
        for index in 0..NAVIGATION.len().min(areas.navigation.height.into()) {
            app.hits.push(HitTarget {
                area: Rect::new(
                    areas.navigation.x,
                    areas.navigation.y + index as u16,
                    areas.navigation.width,
                    1,
                ),
                action: Action::Navigate(index),
            });
        }
    }
    if app.help {
        app.hits.clear();
        let area = centered(frame.area(), 78, 24);
        frame.render_widget(Clear, area);
        frame.render_widget(Paragraph::new("Arrows / j,k   Move rows or scroll the focused reader\nEnter          Open selection / activate focused control\nTab/Shift-Tab  Focus controls\nLeft / Right   Focus list / inspector\nm              Navigation drawer\n/              Filters for the current directory\nPage Up/Down   Previous / next page\n[ / ]          Previous / next transcript entry\nl              Latest transcript entries\nr              Refresh / reconnect\nCtrl-P         Actions\ni / c          Node instances / instance Conversation\ne / s          Edit / save local Connection\nEsc            Back / cancel\nq / Ctrl-C     Quit; review an open draft\nCtrl-Z         Suspend and restore terminal\n\nMouse: click controls or rows; wheel follows its pane.").block(Block::bordered().title("Hangar controls")).style(palette.base()), area);
        button(
            frame,
            app,
            Rect::new(
                area.x + 1,
                area.y + area.height.saturating_sub(2),
                area.width.saturating_sub(2),
                1,
            ),
            "[Close]",
            Action::Back,
            palette,
        );
    }
    if let Some(index) = app.palette {
        app.hits.clear();
        let area = centered(frame.area(), 54, 16);
        frame.render_widget(Clear, area);
        let mut state = ListState::default().with_selected(Some(index));
        frame.render_stateful_widget(
            List::new(COMMANDS.iter().map(|(label, _)| ListItem::new(*label)))
                .block(Block::bordered().title("Actions · Enter / Esc"))
                .style(palette.base())
                .highlight_style(palette.selected())
                .highlight_symbol("› "),
            area,
            &mut state,
        );
        for (row, (_, action)) in COMMANDS
            .iter()
            .enumerate()
            .skip(state.offset())
            .take(area.height.saturating_sub(2).into())
        {
            app.hits.push(HitTarget {
                area: Rect::new(
                    area.x + 1,
                    area.y + 1 + (row - state.offset()) as u16,
                    area.width.saturating_sub(2),
                    1,
                ),
                action: action.clone(),
            });
        }
    }
    if let Some((conversation, selected)) = &app.search_hits {
        app.hits.clear();
        let area = centered(frame.area(), 66, 18);
        frame.render_widget(Clear, area);
        let mut state = ListState::default().with_selected(Some(*selected));
        frame.render_stateful_widget(
            List::new(conversation.matching_anchors.iter().map(|anchor| {
                ListItem::new(format!("Entry {} · {}", anchor.sequence, anchor.entry_id))
            }))
            .block(Block::bordered().title("Matching entries · Enter open / Esc back"))
            .style(palette.base())
            .highlight_style(palette.selected())
            .highlight_symbol("› "),
            area,
            &mut state,
        );
        for (index, anchor) in conversation
            .matching_anchors
            .iter()
            .enumerate()
            .skip(state.offset())
            .take(area.height.saturating_sub(2).into())
        {
            app.hits.push(HitTarget {
                area: Rect::new(
                    area.x + 1,
                    area.y + 1 + (index - state.offset()) as u16,
                    area.width.saturating_sub(2),
                    1,
                ),
                action: Action::Conversation(
                    conversation.id.clone(),
                    Some(anchor.sequence),
                    Some(conversation.latest_sequence),
                ),
            });
        }
        app.hits.push(HitTarget {
            area: Rect::new(
                area.x + 1,
                area.y + area.height - 1,
                area.width.saturating_sub(2),
                1,
            ),
            action: Action::Back,
        });
        frame.render_widget(
            Paragraph::new("[Back to results]").style(palette.base().fg(palette.accent)),
            Rect::new(
                area.x + 1,
                area.y + area.height - 1,
                area.width.saturating_sub(2),
                1,
            ),
        );
    }
    if app.membership.is_some() {
        membership_dialog(frame, app, palette);
    }
    if app.catalog.is_some() {
        catalog_view::draw(frame, app, palette);
    }
    if let Some(form) = &app.form {
        let area = centered(frame.area(), 78, (form.fields.len() as u16 * 2 + 5).min(25));
        app.hits = form
            .draw(frame, area, palette)
            .into_iter()
            .map(|hit| HitTarget {
                area: hit.area,
                action: Action::Edit(hit.action),
            })
            .collect();
    }
    if let Some(focus) = &app.keyboard_focus
        && let Some(hit) = app.hits.iter().find(|hit| &hit.action == focus)
    {
        frame.buffer_mut().set_style(hit.area, palette.selected());
    }
}

fn directory(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let title = app.collection().unwrap().label();
    frame.render_widget(
        Paragraph::new(title).style(palette.base().fg(palette.accent)),
        rows[0],
    );
    let mut controls = vec![("[r Refresh]", Action::Refresh)];
    if app.section == 0 && app.client.is_some() {
        controls.push(("[a Add node]", Action::AddNode));
    }
    if matches!(app.section, 2 | 3) && app.client.is_some() {
        controls.push((
            "[a Add definition]",
            Action::CatalogOpen(crate::catalog::Mode::Add),
        ));
    }
    if !app.collection().unwrap().filter_fields().is_empty() {
        controls.push(("[/ Filters]", Action::Filter));
    }
    if app
        .directory()
        .is_some_and(|directory| directory.has_previous())
    {
        controls.push(("[Previous]", Action::Previous));
        controls.push(("[First]", Action::First));
    }
    if app
        .directory()
        .and_then(|directory| directory.page.as_ref())
        .is_some_and(|page| page.next_cursor.is_some())
    {
        controls.push(("[Next]", Action::Next));
    }
    toolbar(frame, app, rows[1], controls, palette);
    let detail = app.detail.clone();
    let wide = frame.area().width >= 120 && detail.is_some();
    let panes = Layout::horizontal([
        Constraint::Percentage(if wide { 44 } else { 100 }),
        Constraint::Min(0),
    ])
    .split(rows[2]);
    let list_area = if wide { panes[0] } else { rows[2] };
    if wide || detail.is_none() {
        app.list_area = list_area;
        let directory = app.directory().unwrap();
        let selected = directory.selected;
        let items = directory
            .page
            .as_ref()
            .map(|page| {
                page.items
                    .iter()
                    .map(|record| (record.id().to_owned(), row(record)))
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        let block = Block::new()
            .borders(Borders::ALL)
            .title(if app.detail_focus {
                "Records"
            } else {
                "Records · focused"
            })
            .border_style(palette.base().fg(palette.border));
        let inner = block.inner(list_area);
        if items.is_empty() {
            frame.render_widget(block, list_area);
            frame.render_widget(
                Paragraph::new(if directory.loading || app.loading {
                    "Loading…"
                } else if directory.error.is_some() {
                    "Read failed · r Retry"
                } else if directory.filters.is_empty() {
                    "No records."
                } else {
                    "No matching records · / change filters"
                })
                .style(palette.base()),
                inner,
            );
        } else {
            let mut state = ListState::default().with_selected(Some(selected));
            let list =
                List::new(items.iter().map(|(_, text)| {
                    ListItem::new(cell(text, inner.width.saturating_sub(2).into()))
                }))
                .block(block)
                .style(palette.base())
                .highlight_style(palette.selected())
                .highlight_symbol("› ");
            frame.render_stateful_widget(list, list_area, &mut state);
            for (index, (id, _)) in items
                .iter()
                .enumerate()
                .skip(state.offset())
                .take(inner.height.into())
            {
                app.hits.push(HitTarget {
                    area: Rect::new(
                        inner.x,
                        inner.y + (index - state.offset()) as u16,
                        inner.width,
                        1,
                    ),
                    action: Action::Select(id.clone()),
                });
            }
        }
    }
    if let Some(record) = detail {
        let area = if wide { panes[1] } else { rows[2] };
        app.detail_area = area;
        let detail_rows = Layout::vertical([Constraint::Length(1), Constraint::Min(1)]).split(area);
        let mut actions = vec![("[Back]", Action::Back)];
        match &record {
            Record::Node(node) => {
                actions.push(("[i Instances]", Action::Instances(node.id.clone())));
                if node.role != "main" && node.retired_at.is_none() {
                    actions.push(("[d Remove node]", Action::RemoveNode));
                }
            }
            Record::Instance(agent) => {
                if let Some(id) = &agent.conversation_id {
                    actions.push((
                        "[c Conversation]",
                        Action::Conversation(id.clone(), None, None),
                    ));
                }
            }
            Record::Definition(definition) => {
                actions.push((
                    "[c Clone]",
                    Action::CatalogOpen(crate::catalog::Mode::Clone),
                ));
                if definition.origin == "custom" && definition.retired_at.is_none() {
                    actions.push(("[e Edit]", Action::CatalogOpen(crate::catalog::Mode::Edit)));
                    actions.push((
                        "[d Remove]",
                        Action::CatalogOpen(crate::catalog::Mode::Remove),
                    ));
                }
            }
            _ => {}
        }
        toolbar(frame, app, detail_rows[0], actions, palette);
        reader(
            frame,
            &mut app.detail_reader,
            &details(&record),
            detail_rows[1],
            "Details · ← list / → reader",
            palette,
        );
    }
    let directory = app.directory().unwrap();
    let status = directory
        .error
        .as_ref()
        .map(|error| format!("{error} · last view retained · r Retry"))
        .unwrap_or_else(|| {
            directory
                .page
                .as_ref()
                .map(|page| {
                    format!(
                        "{} on page · observed {}{}",
                        page.items.len(),
                        page.as_of,
                        if directory.loading {
                            " · refreshing"
                        } else {
                            ""
                        }
                    )
                })
                .unwrap_or_default()
        });
    frame.render_widget(
        Paragraph::new(cell(&status, rows[3].width.into())).style(palette.base().fg(
            if directory.error.is_some() {
                palette.bad
            } else {
                palette.muted
            },
        )),
        rows[3],
    );
}

fn membership_dialog(frame: &mut Frame, app: &mut App, palette: Palette) {
    app.hits.clear();
    let area = centered(frame.area(), 100, 29);
    frame.render_widget(Clear, area);
    let dialog = app.membership.as_ref().unwrap();
    let title = if dialog.node.is_some() {
        "Remove node membership"
    } else {
        "Add a Secondary node"
    };
    let block = Block::bordered().title(title).style(palette.base());
    let inner = block.inner(area);
    frame.render_widget(block, area);
    let rows = Layout::vertical([
        Constraint::Min(1),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .split(inner);
    let mut text = String::new();
    if let Some(error) = app.error.as_ref() {
        text.push_str(&format!("{error}\n\n"));
    }
    if let Some(error) = app.command.error.as_ref() {
        text.push_str(&format!("{error}\n\n"));
    }
    if let Some(error) = &dialog.error {
        text.push_str(&format!("{error}\n\n"));
    }
    if let Some(target) = &dialog.target {
        text.push_str(&format!(
            "SSH target: {}@{}:{}\nSSH identity reference: {}\nHangar HTTPS API: {}\n\n",
            target.user, target.host, target.port, target.identity_ref, target.https_base
        ));
    }
    if let Some(probe) = &dialog.probe {
        match probe {
            Probe::ConfirmationRequired { fingerprint } => text.push_str(&format!(
                "SSH host fingerprint: {fingerprint}\nApprove this exact fingerprint to verify the installed Hangar.\n")),
            Probe::Verified { fingerprint, expires_at, node_identity, cluster_id, api_major, installed, https_reachable, .. } => {
                text.push_str(&format!("SSH host fingerprint: {fingerprint}\nInstalled identity: {}@{} ({})\nNode ID: {}\nCluster: {cluster_id}\nAPI major: {api_major}\nInstalled: {installed} · HTTPS reachable: {https_reachable}\nProbe expires: {expires_at}\n",
                    node_identity.user, node_identity.host, node_identity.role, node_identity.id));
            }
        }
    }
    if let Some(node) = &dialog.node {
        text.push_str(&format!("Remove {} (SSH port {})\nNode ID: {}\nRole: {} · reachability: {}\nLast observed: {}\n",
            node.name(), node.ssh.port, node.id, node.role, node.reachability, node.observed_at.as_deref().unwrap_or("Never seen")));
        if let Some(coordinator) = &node.coordinator {
            text.push_str(&format!(
                "Its idle Coordinator will also be retired: {} ({})\n",
                reference(coordinator),
                coordinator.id
            ));
        } else {
            text.push_str("No Coordinator is recorded on this node.\n");
        }
        text.push_str("Historical instances and Conversations remain available.\n");
        for blocker in &node.blockers {
            text.push_str(&format!("Blocking reference: {blocker}\n"));
        }
        if let Some(instances) = dialog
            .snapshot
            .as_ref()
            .and_then(|snapshot| snapshot.instances.as_ref())
        {
            text.push_str(&format!(
                "\nHosted instances · observed {}\n",
                instances.as_of
            ));
            if instances.items.is_empty() {
                text.push_str("No instances on this page.\n");
            }
            for instance in &instances.items {
                text.push_str(&format!(
                    "{} · {} · {}\n",
                    instance.label, instance.status, instance.id
                ));
            }
        }
    }
    if let Some(snapshot) = &dialog.snapshot {
        text.push_str(&format!(
            "\nMembership revision: {} · observed {}\n",
            snapshot.membership.membership_revision, snapshot.membership.page.as_of
        ));
    }
    app.detail_area = rows[0];
    reader(
        frame,
        &mut app.membership.as_mut().unwrap().reader,
        &text,
        rows[0],
        "Verification and affected records · j/k scroll",
        palette,
    );
    let mut controls = vec![];
    if app.command.busy {
        frame.render_widget(
            Paragraph::new("Command in progress…").style(palette.base()),
            rows[2],
        );
        return;
    }
    if app.command.locked() {
        controls.push((
            "[Retry same command]",
            Action::Membership(membership::Action::Retry),
        ));
    } else {
        let dialog = app.membership.as_ref().unwrap();
        controls.push(("[Cancel]", Action::Back));
        controls.push((
            "[r Refresh membership]",
            Action::Membership(membership::Action::Refresh),
        ));
        if dialog.target.is_some() {
            controls.push((
                "[Edit SSH target]",
                Action::Membership(membership::Action::Edit),
            ));
            match dialog.probe {
                Some(Probe::ConfirmationRequired { .. }) => controls.push((
                    "[Approve fingerprint]",
                    Action::Membership(membership::Action::Approve),
                )),
                Some(Probe::Verified { .. })
                    if !dialog.loading && dialog.error.is_none() && dialog.snapshot.is_some() =>
                {
                    controls.push(("[Add node]", Action::Membership(membership::Action::Commit)))
                }
                _ => {}
            }
        } else if !dialog.loading
            && dialog.error.is_none()
            && dialog.snapshot.is_some()
            && dialog.node.as_ref().is_some_and(|node| {
                node.role != "main" && node.retired_at.is_none() && node.blockers.is_empty()
            })
        {
            controls.push((
                "[Remove membership]",
                Action::Membership(membership::Action::Commit),
            ));
        }
        let mut instance_controls = vec![];
        if dialog
            .snapshot
            .as_ref()
            .and_then(|snapshot| snapshot.instances.as_ref())
            .is_some_and(|page| page.next_cursor.is_some())
        {
            instance_controls.push((
                "[Next instances]",
                Action::Membership(membership::Action::Next),
            ));
        }
        if dialog.has_previous() {
            instance_controls.push((
                "[First instances]",
                Action::Membership(membership::Action::First),
            ));
        }
        if !instance_controls.is_empty() {
            toolbar(frame, app, rows[1], instance_controls, palette);
        }
    }
    if controls.len() > 3 {
        let remaining = controls.split_off(2);
        toolbar(frame, app, rows[1], controls, palette);
        toolbar(frame, app, rows[2], remaining, palette);
    } else {
        toolbar(frame, app, rows[2], controls, palette);
    }
}

fn row(record: &Record) -> String {
    match record {
        Record::Node(node) => format!(
            "{} · {} · [{}] · {} instances",
            node.name(),
            node.role,
            node.reachability,
            node.instance_count
        ),
        Record::Instance(agent) => format!(
            "{} · [{}] · {} · {}",
            agent.label,
            agent.status,
            reference(&agent.node),
            agent.connector
        ),
        Record::Definition(definition) => format!(
            "{} · {} · r{} · {} live",
            definition.name, definition.origin, definition.revision, definition.live_usage
        ),
        Record::Conversation(conversation) => format!(
            "{} · {} · {} hits · {}",
            reference(&conversation.agent),
            reference(&conversation.node),
            conversation.matching_anchors.len(),
            conversation.latest_at.as_deref().unwrap_or("No entries")
        ),
    }
}

fn details(record: &Record) -> String {
    match record {
        Record::Node(node) => format!(
            "{}\nNode ID: {}\nRole: {}\nReachability: {}\nLast observed: {}\nSSH port: {}\nHTTPS API: {}\nCoordinator: {}\nLive instances: {}\nMembership revision: {}\nRetired: {}\nBlocking references: {}",
            node.name(),
            node.id,
            node.role,
            node.reachability,
            node.observed_at.as_deref().unwrap_or("Never seen"),
            node.ssh.port,
            node.https_base,
            node.coordinator
                .as_ref()
                .map(reference)
                .unwrap_or("Not provisioned"),
            node.instance_count,
            node.membership_revision,
            node.retired_at.as_deref().unwrap_or("No"),
            serde_json::to_string_pretty(&node.blockers).unwrap_or_default()
        ),
        Record::Instance(agent) => format!(
            "{}\nInstance ID: {}\nNode: {} ({})\nStatus: {}\nReachability: {}\nObserved: {}\nWorkspace: {}\nProject: {}\nGroup: {} ({})\nBase responsibility: {}\nTemplate: {} ({})\nHarness: {} ({})\nBound revisions: {:?}\nConnector: {}\nModel: {}\nEffort: {}\nThread: {}\nConversation: {}\nEnded: {}\nEnd reason: {}",
            agent.label,
            agent.id,
            reference(&agent.node),
            agent.node.id,
            agent.status,
            agent.reachability,
            agent.observed_at.as_deref().unwrap_or("Never seen"),
            agent.workspace,
            agent.project_id.as_deref().unwrap_or("None"),
            reference(&agent.group),
            agent.group.id,
            agent.base_group,
            reference(&agent.template),
            agent.template.id,
            reference(&agent.harness),
            agent.harness.id,
            agent.bound_revisions,
            agent.connector,
            agent.model,
            agent.effort,
            agent.thread_ref.as_deref().unwrap_or("Not bound"),
            agent.conversation_id.as_deref().unwrap_or("None"),
            agent.ended_at.as_deref().unwrap_or("No"),
            agent.end_reason.as_deref().unwrap_or("None")
        ),
        Record::Definition(definition) => format!(
            "{}\n{}\nID: {}\nOrigin: {}\nRevision: {}\nLive instances: {}\nSource: {} (revision {})\nRetired: {}\nCompatible templates: {}\n\n{}",
            definition.name,
            definition.description,
            definition.id,
            definition.origin,
            definition.revision,
            definition.live_usage,
            definition.source_id.as_deref().unwrap_or("None"),
            definition.source_revision.unwrap_or(0),
            definition.retired_at.as_deref().unwrap_or("No"),
            definition.compatible_template_ids.join(", "),
            serde_json::to_string_pretty(&definition.fields).unwrap_or_default()
        ),
        Record::Conversation(conversation) => format!(
            "Conversation: {}\nAgent: {}\nNode: {}\nLatest: {}",
            conversation.id,
            reference(&conversation.agent),
            reference(&conversation.node),
            conversation.latest_at.as_deref().unwrap_or("No entries")
        ),
    }
}

fn transcript(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Min(1),
        Constraint::Length(1),
    ])
    .split(area);
    let title = format!(
        "Conversation {}",
        app.transcript.id.as_deref().unwrap_or("")
    );
    frame.render_widget(
        Paragraph::new(cell(&title, area.width.into())).style(palette.base().fg(palette.accent)),
        rows[0],
    );
    toolbar(
        frame,
        app,
        rows[1],
        vec![
            ("[Back]", Action::Back),
            ("[Refresh]", Action::Refresh),
            ("[Older]", Action::Previous),
            ("[Newer]", Action::Next),
            ("[l Latest]", Action::Latest),
        ],
        palette,
    );
    let status = app
        .transcript
        .error
        .as_ref()
        .or(app.transcript.latest_error.as_ref())
        .cloned()
        .unwrap_or_else(|| {
            if app.transcript.incoming() > 0 {
                format!(
                    "{} new entries · l Latest · reading position preserved",
                    app.transcript.incoming()
                )
            } else {
                app.transcript
                    .window
                    .as_ref()
                    .map(|window| {
                        format!(
                            "Snapshot {}{}",
                            window.as_of,
                            if app.transcript.loading {
                                " · refreshing"
                            } else {
                                ""
                            }
                        )
                    })
                    .unwrap_or_else(|| "Loading transcript…".into())
            }
        });
    frame.render_widget(
        Paragraph::new(cell(&status, area.width.into())).style(palette.base().fg(palette.muted)),
        rows[2],
    );
    app.detail_area = rows[3];
    let text = app.transcript.current().map(|entry| {
        let files = entry.attachments.iter().map(|file| format!("{} · {}", file.filename, file.hash)).collect::<Vec<_>>().join("\n");
        format!("Entry {} · {}\nActor: {}\nUTC: {}\nDelivery: {}\nDM route: {}\nTask: {}\nAttachments:\n{}\n\n{}", entry.sequence, entry.kind, entry.actor_label.as_deref().or(entry.actor.id.as_deref()).unwrap_or(&entry.actor.kind), entry.at, entry.delivery_state.as_deref().unwrap_or("Not applicable"), entry.dm.as_ref().map(ToString::to_string).unwrap_or_else(|| "None".into()), entry.task_ref.as_ref().map(|task| format!("{} / entry {}", task.task_id, task.entry_id.as_deref().unwrap_or("Not linked"))).unwrap_or_else(|| "None".into()), files, entry.text)
    }).unwrap_or_else(|| if app.transcript.loading { "Loading…".into() } else { "No entries in this window.".into() });
    let entry = app
        .transcript
        .current()
        .map(|entry| format!("Entry {} · [ / ] change entry · j/k scroll", entry.sequence))
        .unwrap_or_else(|| "Transcript".into());
    reader(
        frame,
        &mut app.transcript.reader,
        &text,
        rows[3],
        &entry,
        palette,
    );
    toolbar(
        frame,
        app,
        rows[4],
        vec![
            ("[Previous entry · []", Action::PreviousEntry),
            ("[Next entry · ]]", Action::NextEntry),
        ],
        palette,
    );
}

fn operator(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([
        Constraint::Length(1),
        Constraint::Length(1),
        Constraint::Min(1),
    ])
    .split(area);
    frame.render_widget(
        Paragraph::new(NAVIGATION[app.section]).style(palette.base().fg(palette.accent)),
        rows[0],
    );
    let controls = if app.section == 7 {
        vec![
            ("[e Edit connection]", Action::Connection),
            ("[s Save profile]", Action::SaveConnection),
        ]
    } else {
        vec![("[r Refresh]", Action::Refresh)]
    };
    toolbar(frame, app, rows[1], controls, palette);
    app.detail_area = rows[2];
    let mut text = match app.section {
        5 => app
            .config
            .as_ref()
            .map(|config| {
                format!(
                    "Target: {}\nRevision: {}\nObserved: {}\n\n{}\n\nHandle drift:\n{}",
                    config.data.target,
                    config.data.revision,
                    config.data.observed_at,
                    config
                        .data
                        .settings
                        .iter()
                        .map(|setting| format!(
                            "{}: {}{}",
                            setting.label,
                            setting
                                .configured
                                .map(|configured| if configured {
                                    "Configured".into()
                                } else {
                                    "Unset".into()
                                })
                                .unwrap_or_else(|| setting.effective.to_string()),
                            if setting.restart_required {
                                " (restart required)"
                            } else {
                                ""
                            }
                        ))
                        .collect::<Vec<_>>()
                        .join("\n"),
                    config.data.drift
                )
            })
            .unwrap_or_else(|| "Loading Config…".into()),
        6 => app
            .commander
            .as_ref()
            .map(|commander| {
                format!(
                    "Observed: {}\n\n{}\n\nDaily (UTC):\n{}",
                    commander.as_of,
                    commander
                        .metrics
                        .iter()
                        .map(|metric| format!(
                            "{}: {} {} · {}",
                            metric.code,
                            metric
                                .value
                                .map(|value| value.to_string())
                                .unwrap_or_else(|| "Unknown".into()),
                            metric.unit,
                            metric.state
                        ))
                        .collect::<Vec<_>>()
                        .join("\n"),
                    commander
                        .daily
                        .iter()
                        .map(|day| format!(
                            "{}: {}",
                            day.date,
                            day.metrics
                                .iter()
                                .map(|metric| format!(
                                    "{}={}",
                                    metric.code,
                                    metric
                                        .value
                                        .map(|value| value.to_string())
                                        .unwrap_or_else(|| "Unknown".into())
                                ))
                                .collect::<Vec<_>>()
                                .join(" · ")
                        ))
                        .collect::<Vec<_>>()
                        .join("\n")
                )
            })
            .unwrap_or_else(|| "Loading Commander…".into()),
        _ => format!(
            "Profile: {}\nEndpoint: {}\nCluster CA: {}\nTheme: {}\nMouse: {}\nMotion: {}\n\nExplicit URL overrides remain temporary until Save profile.",
            app.profile_name,
            app.settings.url.as_deref().unwrap_or("Not set"),
            app.settings
                .ca_file
                .as_ref()
                .map(|path| path.display().to_string())
                .unwrap_or_else(|| "Host trust".into()),
            app.settings.theme,
            app.settings.mouse,
            app.settings.motion
        ),
    };
    if let Some(error) = &app.error {
        text.push_str(&format!("\n\nLast operation failed:\n{error}"));
    }
    reader(
        frame,
        &mut app.detail_reader,
        &text,
        rows[2],
        NAVIGATION[app.section],
        palette,
    );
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
