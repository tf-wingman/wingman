use std::process::Command;

#[test]
fn help_and_version_do_not_enter_terminal_modes() {
    for argument in ["--help", "--version"] {
        let output = Command::new(env!("CARGO_BIN_EXE_wingman-hangar"))
            .arg(argument)
            .output()
            .unwrap();
        assert!(output.status.success());
        assert!(String::from_utf8_lossy(&output.stdout).contains("wingman-hangar"));
        assert!(!output.stdout.contains(&27));
    }
}

#[test]
fn noninteractive_startup_has_a_plain_diagnostic() {
    let output = Command::new(env!("CARGO_BIN_EXE_wingman-hangar"))
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("interactive terminal"));
    assert!(!output.stdout.contains(&27));
    assert!(!output.stderr.contains(&27));
}
