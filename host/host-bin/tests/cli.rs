//! Runs the built `buildx-host` binary.

use std::process::Command;

const BIN: &str = env!("CARGO_BIN_EXE_buildx-host");

#[test]
fn version_prints_the_workspace_version_and_exits_zero() {
    let out = Command::new(BIN)
        .arg("--version")
        .output()
        .expect("spawn buildx-host");
    assert_eq!(out.status.code(), Some(0));
    let stdout = String::from_utf8(out.stdout).expect("utf-8 stdout");
    assert_eq!(
        stdout.trim_end(),
        format!("buildx-host {}", env!("CARGO_PKG_VERSION"))
    );
    assert!(out.stderr.is_empty());
}

#[test]
fn unknown_argument_is_a_usage_error() {
    let out = Command::new(BIN)
        .arg("--bogus")
        .output()
        .expect("spawn buildx-host");
    assert_eq!(out.status.code(), Some(64));
    assert!(out.stdout.is_empty());
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("usage_error"), "{stderr}");
    assert!(stderr.contains("usage: buildx-host --version"), "{stderr}");
}

#[test]
fn no_arguments_is_a_usage_error() {
    let out = Command::new(BIN).output().expect("spawn buildx-host");
    assert_eq!(out.status.code(), Some(64));
    assert!(out.stdout.is_empty());
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("usage_error"), "{stderr}");
}
