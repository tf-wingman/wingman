use std::process::Command;

#[test]
fn help_and_version_do_not_need_an_interactive_terminal() {
    for option in ["--help", "--version"] {
        let result = Command::new(env!("CARGO_BIN_EXE_wingman-formation"))
            .arg(option)
            .output()
            .unwrap();
        assert!(result.status.success());
        let text = String::from_utf8_lossy(&result.stdout);
        assert!(text.contains("wingman-formation"));
        assert!(!text.contains('\u{1b}'));
    }
}
#[test]
fn noninteractive_startup_stays_plain_and_does_not_enter_terminal_modes() {
    let result = Command::new(env!("CARGO_BIN_EXE_wingman-formation"))
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(2));
    assert!(result.stdout.is_empty());
    let text = String::from_utf8_lossy(&result.stderr);
    assert!(text.contains("requires an interactive terminal"));
    assert!(!text.contains('\u{1b}'));
}
