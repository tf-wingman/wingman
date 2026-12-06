use std::io::{self, IsTerminal};
use wingman_terminal::Arguments;

#[tokio::main]
async fn main() {
    let arguments = Arguments::parse_for("wingman-file-store");
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("wingman-file-store requires an interactive terminal");
        std::process::exit(2);
    }
    if let Err(error) = wingman_file_store::app::run(arguments).await {
        eprintln!("{}", wingman_terminal::text::inert(&format!("{error:#}")));
        std::process::exit(1);
    }
}
