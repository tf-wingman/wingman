//! Inert payload, assignment and connection inspection.

use super::*;

pub(super) fn inspector(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    if app.task_history.history_mode && matches!(app.detail, Some(Detail::Task(_))) {
        super::task::draw(frame, app, area, palette);
        return;
    }
    if matches!(app.detail, Some(Detail::Task(_))) {
        let rows = Layout::vertical([
            Constraint::Length(1),
            Constraint::Length(1),
            Constraint::Min(1),
        ])
        .split(area);
        toolbar(
            frame,
            app,
            rows[0],
            vec![
                ("[Back]".into(), Action::Back),
                ("[h History]".into(), Action::TaskHistory),
                ("[v Revision]".into(), Action::TaskRevision),
                ("[c Current]".into(), Action::TaskCurrent),
            ],
            palette,
        );
        toolbar(
            frame,
            app,
            rows[1],
            vec![
                ("[l Links]".into(), Action::TaskLinks),
                ("[Focus list]".into(), Action::FocusList),
                ("[Focus detail]".into(), Action::FocusDetail),
            ],
            palette,
        );
        if let Some(Detail::Task(task)) = &app.detail {
            let text = task_text(task);
            app.detail_area = rows[2];
            render_reader(frame, app, rows[2], &text, "Task payload", palette);
        }
        return;
    }
    let rows = Layout::vertical([Constraint::Length(1), Constraint::Min(1)]).split(area);
    let mut controls = vec![
        ("[Back]".into(), Action::Back),
        ("[Focus list]".into(), Action::FocusList),
        ("[Focus detail]".into(), Action::FocusDetail),
    ];
    if let Some(Detail::Project(project)) = &app.detail {
        controls.push((
            "[Project board]".into(),
            Action::ProjectBoard(project.id.clone()),
        ));
    }
    toolbar(frame, app, rows[0], controls, palette);
    let text = match &app.detail {
        Some(Detail::Task(task)) => task_text(task),
        Some(Detail::Project(project)) => project_text(project),
        None => app
            .error
            .clone()
            .unwrap_or_else(|| "Loading detail…".into()),
    };
    app.detail_area = rows[1];
    render_reader(
        frame,
        app,
        rows[1],
        &text,
        if app.detail_focus {
            "Detail · scroll"
        } else {
            "Detail"
        },
        palette,
    );
}
pub(super) fn connection(frame: &mut Frame, app: &mut App, area: Rect, palette: Palette) {
    let rows = Layout::vertical([Constraint::Length(1), Constraint::Min(1)]).split(area);
    toolbar(
        frame,
        app,
        rows[0],
        vec![
            ("[Edit connection]".into(), Action::Connection),
            ("[Save profile]".into(), Action::SaveConnection),
        ],
        palette,
    );
    let text = format!(
        "Profile: {}\nEndpoint: {}\nCluster CA: {}\nTheme: {}\nMouse: {}\nMotion: {}\n\nExplicit URL overrides remain temporary until Save profile.\n\n{}",
        app.profile_name,
        app.settings.url.as_deref().unwrap_or("Not set"),
        app.settings
            .ca_file
            .as_ref()
            .map(|path| path.display().to_string())
            .unwrap_or_else(|| "Host trust".into()),
        app.settings.theme,
        app.settings.mouse,
        app.settings.motion,
        app.error.as_deref().unwrap_or("")
    );
    app.detail_area = rows[1];
    render_reader(frame, app, rows[1], &text, "Connection", palette);
}
pub(super) fn render_reader(
    frame: &mut Frame,
    app: &mut App,
    area: Rect,
    text: &str,
    title: &str,
    palette: Palette,
) {
    let block = Block::bordered().title(title).style(palette.base());
    let inner = block.inner(area);
    frame.render_widget(block, area);
    app.reader.set(text, inner.width.into());
    let text = app
        .reader
        .visible(inner.height.into())
        .collect::<Vec<_>>()
        .join("\n");
    frame.render_widget(Paragraph::new(text).style(palette.base()), inner);
}
pub fn project_text(project: &Project) -> String {
    let resources = project
        .resources
        .iter()
        .map(|resource| {
            format!(
                "{} · {}: {}",
                resource.kind, resource.label, resource.reference
            )
        })
        .collect::<Vec<_>>()
        .join("\n");
    format!(
        "{}\nID: {}\nProject Manager: {} ({})\nWorkspace: {}\nTasks: {}\nProject Library: {}\n\nResources:\n{}",
        project.name,
        project.id,
        label(&project.project_manager),
        project.project_manager.id,
        project.workspace,
        project.task_count,
        project.library_id,
        resources
    )
}
pub fn task_text(task: &Task) -> String {
    let roles = task
        .roles
        .iter()
        .map(|(role, assignment)| {
            format!(
                "{}: {}",
                role.label(),
                assignment
                    .as_ref()
                    .map(|assignment| format!(
                        "{} ({}) · {}",
                        label(&assignment.agent),
                        assignment.agent.id,
                        assignment
                            .node
                            .as_ref()
                            .map(label)
                            .unwrap_or("Unknown node")
                    ))
                    .unwrap_or_else(|| "Not assigned".into())
            )
        })
        .collect::<Vec<_>>()
        .join("\n");
    let payload = &task.original_payload;
    let files = payload
        .attachments
        .iter()
        .map(|file| format!("{} · {}", file.filename, file.hash))
        .collect::<Vec<_>>()
        .join("\n");
    let mut text = format!(
        "{}\nTask: {}\nProject: {}\nStatus: {}\nRevision: {}\nSaved phase: {}\n\n{}\n\nOriginal payload\n{}\n{}\nAttachments:\n{}",
        task.effective_payload.title,
        task.id,
        label(&task.project),
        task.status.label(),
        task.sequence,
        task.prior_phase
            .map(|phase| phase.label())
            .unwrap_or("None"),
        roles,
        payload.title,
        payload.description,
        files
    );
    if task.effective_payload.title != payload.title
        || task.effective_payload.description != payload.description
        || task
            .effective_payload
            .attachments
            .iter()
            .map(|file| (&file.hash, &file.filename))
            .ne(payload
                .attachments
                .iter()
                .map(|file| (&file.hash, &file.filename)))
    {
        let effective = &task.effective_payload;
        text.push_str(&format!(
            "\n\nEffective payload\n{}\n{}\nAttachments:\n{}",
            effective.title,
            effective.description,
            effective
                .attachments
                .iter()
                .map(|file| format!("{} · {}", file.filename, file.hash))
                .collect::<Vec<_>>()
                .join("\n")
        ));
    }
    if let Some(pause) = &task.pause {
        text.push_str(&format!(
            "\n\nPaused: {}\n{} · {}",
            pause.reason,
            pause.role.label(),
            pause.at
        ));
    }
    if let Some(stop) = &task.stop {
        text.push_str(&format!("\n\nTask-wide stop: {}\n{}\nIssuer: {} {}\nRequested: {}\nExecution stopped: {}\nCancellation cutoff: {}",stop.state,stop.reason,stop.issuer.kind,stop.issuer.id.as_deref().unwrap_or(""),stop.requested_at,stop.stopped_at.as_deref().unwrap_or("Not confirmed"),stop.cutoff_at));
    }
    text.push_str(&format!(
        "\n\nRelated Tasks:\n{}\nSuccessor: {}",
        task.related_task_ids.join("\n"),
        task.successor_id.as_deref().unwrap_or("None")
    ));
    text
}
