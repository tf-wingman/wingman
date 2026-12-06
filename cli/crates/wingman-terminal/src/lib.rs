//! Shared terminal lifecycle, service connections and local client settings.

use clap::{CommandFactory, FromArgMatches, Parser};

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
}

impl Arguments {
    pub fn parse_for(command: &'static str) -> Self {
        let matches = Self::command().name(command).get_matches();
        Self::from_arg_matches(&matches).unwrap_or_else(|error| error.exit())
    }
}
