//! Local selection and the command overlays for the Coding terminal.

use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
};

use anyhow::Result;
use clap::Parser;
use crossterm::event::{KeyCode, KeyEvent};
use sha2::{Digest, Sha256};
use uuid::Uuid;
use wingman_terminal::{Arguments, text::TextInput, theme::THEMES};

#[derive(Parser)]
#[command(
    name = "wingman-coding",
    version,
    about = "Open a Wingman Coding Conversation"
)]
pub struct Options {
    #[command(flatten)]
    pub connection: Arguments,
    /// Open this Agent Instance by UUID.
    #[arg(long)]
    pub thread: Option<Uuid>,
}

pub struct LastThread(PathBuf);

impl LastThread {
    pub fn new(preferences: &Path, identity: &str) -> Self {
        let directory = preferences.with_extension("coding-threads");
        let hash = hex::encode(Sha256::digest(identity.as_bytes()));
        Self(directory.join(hash))
    }

    pub fn load(&self) -> Option<Uuid> {
        fs::read_to_string(&self.0).ok()?.trim().parse().ok()
    }

    pub fn save(&self, id: Uuid) -> Result<()> {
        let directory = self.0.parent().expect("selection directory");
        fs::create_dir_all(directory)?;
        let mut file = tempfile::NamedTempFile::new_in(directory)?;
        writeln!(file, "{id}")?;
        file.persist(&self.0)?;
        Ok(())
    }
}

pub struct ThemePicker {
    pub query: TextInput,
    pub selection: usize,
    pub from_command: bool,
}

impl ThemePicker {
    pub fn new(current: &str, from_command: bool) -> Self {
        Self {
            query: TextInput::default(),
            selection: THEMES
                .iter()
                .position(|theme| *theme == current)
                .unwrap_or(0),
            from_command,
        }
    }

    pub fn filtered(&self) -> impl Iterator<Item = &'static str> {
        let query = self.query.text().to_ascii_lowercase();
        THEMES
            .into_iter()
            .filter(move |theme| theme.contains(&query))
    }

    pub fn selected(&self) -> Option<&'static str> {
        self.filtered().nth(self.selection)
    }

    pub fn key(&mut self, key: KeyEvent) {
        match key.code {
            KeyCode::Up => self.selection = self.selection.saturating_sub(1),
            KeyCode::Down => {
                self.selection = (self.selection + 1).min(self.filtered().count().saturating_sub(1))
            }
            _ if self.query.handle(key) => self.selection = 0,
            _ => {}
        }
    }

    pub fn paste(&mut self, value: &str) {
        self.query.insert(value);
        self.selection = 0;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saved_selection_is_scoped_to_the_validated_endpoint() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("clients.toml");
        let first = LastThread::new(&path, "https://one/api/#cluster-one");
        let second = LastThread::new(&path, "https://two/api/#cluster-one");
        let other = LastThread::new(&path, "https://one/api/#cluster-two");
        let id = Uuid::new_v4();
        first.save(id).unwrap();
        assert_eq!(first.load(), Some(id));
        assert_eq!(second.load(), None);
        assert_eq!(other.load(), None);
    }
}
