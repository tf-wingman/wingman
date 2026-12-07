//! One owner for terminal modes, including error and suspend restoration.

use anyhow::Result;
use crossterm::cursor::{Hide, Show};
use crossterm::event::{
    DisableBracketedPaste, DisableMouseCapture, EnableBracketedPaste, EnableMouseCapture,
};
use crossterm::execute;
use crossterm::terminal::{
    EnterAlternateScreen, LeaveAlternateScreen, disable_raw_mode, enable_raw_mode,
};
use ratatui::Terminal;
use ratatui::backend::CrosstermBackend;
use std::io::{Stdout, stdout};

pub type Screen = Terminal<CrosstermBackend<Stdout>>;

#[cfg(unix)]
pub const SUSPEND_SIGNAL: i32 = nix::sys::signal::Signal::SIGTSTP as i32;

pub struct TerminalSession {
    pub screen: Screen,
    mouse: bool,
    active: bool,
}

impl TerminalSession {
    pub fn enter(mouse: bool) -> Result<Self> {
        let mut session = Self {
            screen: Terminal::new(CrosstermBackend::new(stdout()))?,
            mouse,
            active: false,
        };
        session.resume()?;
        let previous = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |information| {
            restore_stdout();
            previous(information);
        }));
        Ok(session)
    }

    pub fn resume(&mut self) -> Result<()> {
        enable_raw_mode()?;
        self.active = true;
        execute!(
            self.screen.backend_mut(),
            EnterAlternateScreen,
            EnableBracketedPaste,
            Hide
        )?;
        if self.mouse {
            execute!(self.screen.backend_mut(), EnableMouseCapture)?;
        }
        self.repaint()?;
        Ok(())
    }

    /// Full-screen repaint without competing with the async reader for cursor replies.
    pub fn repaint(&mut self) -> Result<()> {
        let area = self.screen.size()?.into();
        self.screen.resize(area)?;
        Ok(())
    }

    pub fn restore(&mut self) {
        if self.active {
            restore_stdout();
            self.active = false;
        }
    }

    pub fn set_mouse(&mut self, enabled: bool) -> Result<()> {
        if enabled {
            execute!(self.screen.backend_mut(), EnableMouseCapture)?;
        } else {
            execute!(self.screen.backend_mut(), DisableMouseCapture)?;
        }
        self.mouse = enabled;
        Ok(())
    }

    #[cfg(unix)]
    pub fn suspend_process(&mut self) -> Result<()> {
        use nix::sys::signal::{Signal, kill};
        use nix::unistd::Pid;

        self.restore();
        kill(Pid::this(), Signal::SIGSTOP)?;
        self.resume()
    }
}

impl Drop for TerminalSession {
    fn drop(&mut self) {
        self.restore();
    }
}

fn restore_stdout() {
    let _ = execute!(
        stdout(),
        DisableMouseCapture,
        DisableBracketedPaste,
        Show,
        LeaveAlternateScreen
    );
    let _ = disable_raw_mode();
}
