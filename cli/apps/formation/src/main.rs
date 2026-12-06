use std::io::{self, IsTerminal};
use wingman_terminal::Arguments;

#[tokio::main]
async fn main() {
    let arguments = Arguments::parse_for("wingman-formation");
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("wingman-formation requires an interactive terminal");
        std::process::exit(2);
    }
    if let Err(error) = wingman_formation::app::run(arguments).await {
        eprintln!("{}", wingman_terminal::text::inert(&format!("{error:#}")));
        std::process::exit(1);
    }
}
