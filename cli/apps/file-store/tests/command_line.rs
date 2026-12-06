use std::process::Command;

#[test]
fn help_and_version_work_without_a_terminal() {
    for argument in ["--help", "--version"] {
        let output = Command::new(env!("CARGO_BIN_EXE_wingman-file-store"))
            .arg(argument)
            .output()
            .expect("run the installed command entry point");
        assert!(output.status.success());
        assert!(!output.stdout.contains(&27));
        assert!(!output.stdout.is_empty());
        assert!(String::from_utf8_lossy(&output.stdout).contains("wingman-file-store"));
    }
}

#[test]
fn noninteractive_invocation_preserves_plain_output() {
    let output = Command::new(env!("CARGO_BIN_EXE_wingman-file-store"))
        .output()
        .expect("run the installed command entry point");
    assert_eq!(output.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&output.stderr).contains("interactive terminal"));
    assert!(!output.stdout.contains(&27));
    assert!(!output.stderr.contains(&27));
}
