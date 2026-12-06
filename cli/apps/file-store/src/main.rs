use std::io::{self, IsTerminal};
use wingman_terminal::Arguments;

fn main() {
    let _arguments = Arguments::parse_for("wingman-file-store");
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("wingman-file-store requires an interactive terminal");
        std::process::exit(2);
    }
}
