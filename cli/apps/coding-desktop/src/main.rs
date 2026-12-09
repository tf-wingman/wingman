#[cfg(target_os = "linux")]
mod app;
#[cfg(target_os = "linux")]
mod theme;

#[cfg(target_os = "linux")]
fn main() -> std::process::ExitCode {
    use clap::Parser;
    match app::run(app::Arguments::parse()) {
        Ok(code) => code.into(),
        Err(error) => {
            eprintln!("wingman-coding-desktop: {error:#}");
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn main() -> std::process::ExitCode {
    eprintln!("wingman-coding-desktop requires Linux");
    std::process::ExitCode::FAILURE
}
