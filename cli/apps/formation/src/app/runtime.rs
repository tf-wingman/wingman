//! Terminal modes, input events and bounded background replies share one event loop.

use super::{Action, App, FormAction, retryable};
use crate::view;
use anyhow::Result;
use crossterm::event::{Event, EventStream, KeyCode, KeyModifiers, MouseButton, MouseEventKind};
use futures_util::StreamExt;
use ratatui::layout::Position;
use std::time::{Duration, Instant};
use tokio::sync::mpsc;
use wingman_terminal::{
    Arguments,
    terminal::TerminalSession,
    theme::{ColorDepth, Palette},
};

pub async fn run(arguments: Arguments) -> Result<()> {
    let (io_sender, mut io_receiver) = mpsc::channel(16);
    let (board_sender, mut board_receiver) = mpsc::channel(16);
    let (project_sender, mut project_receiver) = mpsc::channel(16);
    let (task_sender, mut task_receiver) = mpsc::channel(16);
    let (analytics_sender, mut analytics_receiver) = mpsc::channel(16);
    let (config_sender, mut config_receiver) = mpsc::channel(16);
    let mut app = App::new(
        arguments,
        io_sender,
        board_sender,
        project_sender,
        task_sender,
        analytics_sender,
        config_sender,
    )?;
    let mut terminal = TerminalSession::enter(app.settings.mouse)?;
    let mut events = EventStream::new();
    let mut next_paint = Instant::now();
    let mut mouse = app.settings.mouse;
    let mut observation = tokio::time::interval(Duration::from_secs(10));
    #[cfg(unix)]
    let mut suspend = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::from_raw(
        wingman_terminal::terminal::SUSPEND_SIGNAL,
    ))?;
    #[cfg(unix)]
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
    while !app.quit {
        if app.dirty && Instant::now() >= next_paint {
            if mouse != app.settings.mouse {
                mouse = app.settings.mouse;
                terminal.set_mouse(mouse)?;
            }
            let palette = Palette::new(&app.settings.theme, ColorDepth::detect())?;
            terminal
                .screen
                .draw(|frame| view::draw(frame, &mut app, palette))?;
            app.dirty = false;
            next_paint = Instant::now() + Duration::from_millis(33);
        }
        let retry = app
            .retry_at
            .unwrap_or_else(|| Instant::now() + Duration::from_secs(3600));
        tokio::select! {
            event=events.next()=>match event{
                Some(Ok(Event::Key(key)))if key.code==KeyCode::Char('z')&&key.modifiers.contains(KeyModifiers::CONTROL)=>{terminal.suspend_process()?;app.dirty=true;},
                Some(Ok(Event::Key(key)))=>app.key(key),Some(Ok(Event::Resize(_, _)))=>{terminal.screen.clear()?;app.pointer.clear();app.keyboard_focus=None;app.dirty=true;},
                Some(Ok(Event::Paste(text)))=>if let Some(form)=&mut app.form{form.paste(&text);app.dirty=true;},
                Some(Ok(Event::Mouse(event)))if app.settings.mouse=>{let position=Position::new(event.column,event.row);match event.kind{
                    MouseEventKind::Down(MouseButton::Left)=>app.pointer.press(position,&app.hits),MouseEventKind::Up(MouseButton::Left)=>if let Some(action)=app.pointer.release(position,&app.hits){if let Action::Edit(FormAction::Focus(index))=&action && let Some(target)=app.hits.iter().find(|hit|hit.action==action) && let Some(form)=&mut app.form{form.click(*index,usize::from(position.x-target.area.x),target.area.width.into());}app.action(action);},
                    MouseEventKind::ScrollDown|MouseEventKind::ScrollUp if app.form.is_none()&&!app.help&&app.palette.is_none()&&!app.navigation&&app.task_links.is_none()=>{if app.history_area.contains(position) && app.task_history.history_mode {app.detail_focus=true;app.keyboard_focus=None;app.task_history.move_entry(if event.kind==MouseEventKind::ScrollDown{3}else{-3});app.pointer.clear();app.dirty=true;continue;}
                    if app.detail_area.contains(position){app.detail_focus=true;}else if let Some((lane,_))=app.list_areas.iter().find(|(_,area)|area.contains(position)){if app.board.lane!=*lane{app.board.select_lane(*lane);}app.detail_focus=false;}else if app.projects_area.contains(position)||app.analytics_area.contains(position){app.detail_focus=false;}else{continue;}app.move_selection(if event.kind==MouseEventKind::ScrollDown{3}else{-3});},_=>{},
                }},Some(Err(error))=>return Err(error.into()),None=>break,_=>{},
            },
            Some(reply)=io_receiver.recv()=>app.io_reply(reply),
            Some(reply)=board_receiver.recv()=>{let retry=reply.result.as_ref().err().is_some_and(retryable);if app.board.accept(reply){if retry{app.retry_later();}app.pointer.clear();app.dirty=true;}},
            Some(reply)=project_receiver.recv()=>{let retry=reply.result.as_ref().err().is_some_and(retryable);if app.projects.accept(reply){if retry{app.retry_later();}app.pointer.clear();app.dirty=true;}},
            Some(reply)=task_receiver.recv()=>{if app.task_history.accept(reply){app.pointer.clear();app.dirty=true;}},
            Some(reply)=analytics_receiver.recv()=>{let retry=reply.result.as_ref().err().is_some_and(retryable);if app.analytics.accept(reply){if retry{app.retry_later();}app.pointer.clear();app.dirty=true;}},
            Some(reply)=config_receiver.recv()=>{let retry=matches!(&reply,crate::config::Reply::Read{result:Err(error),..} if retryable(error));if app.configuration.accept(reply,app.config_sender.clone()){if retry{app.retry_later();}app.pointer.clear();app.dirty=true;}},
            _=observation.tick(),if matches!(app.detail, Some(super::Detail::Task(_))) && app.client.is_some()=>{app.task_history.poll(app.client.clone().unwrap(),app.task_sender.clone());},
            _=tokio::time::sleep_until(retry.into()),if app.retry_at.is_some()=>app.connect(true),
            _=tokio::time::sleep_until(next_paint.into()),if app.dirty=>{},
            _=tokio::signal::ctrl_c()=>app.action(Action::Quit),_=suspend.recv()=>{terminal.suspend_process()?;app.dirty=true;},_=terminate.recv()=>break,
        }
    }
    drop(terminal);
    Ok(())
}
