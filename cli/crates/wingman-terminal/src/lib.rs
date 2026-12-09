//! Shared terminal lifecycle, service connections and local client settings.

use clap::{CommandFactory, FromArgMatches, Parser};
use std::path::PathBuf;

pub mod cache;
pub mod form;
pub mod operator;
pub mod reader;
pub mod shell;
pub mod terminal;
pub mod text;
pub mod textarea;
pub mod theme;

pub use wingman_client::{api, profile};

#[derive(Debug, Parser)]
#[command(version, about = "Inspect a Wingman service from the terminal")]
pub struct Arguments {
    /// HTTPS API base, including any path prefix.
    #[arg(long)]
    pub url: Option<String>,
    /// Local connection profile.
    #[arg(long, default_value = "default")]
    pub profile: String,
    /// Use keyboard input and native terminal text selection.
    #[arg(long)]
    pub no_mouse: bool,
    /// Additional cluster CA certificate in PEM format.
    #[arg(long)]
    pub ca_file: Option<PathBuf>,
    /// Alternate local profiles file.
    #[arg(long)]
    pub config: Option<PathBuf>,
}

impl Arguments {
    pub fn parse_for(command: &'static str) -> Self {
        let matches = Self::command().name(command).get_matches();
        Self::from_arg_matches(&matches).unwrap_or_else(|error| error.exit())
    }
}
