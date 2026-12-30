//! A "push" argument to a program that is not git, a program named like gh or glab, and "gh" in a message are
//! not code-host calls.

use std::process::Command;

const BIN: &str = env!("CARGO_PKG_NAME");

pub fn image() -> std::io::Result<std::process::ExitStatus> {
    Command::new("docker").args(["push", "registry.local/image"]).status()
}

pub fn lookalikes() -> String {
    let _ = Command::new("ghc").arg("--version").status();
    let _ = Command::new("glab-config-lint").status();
    let _ = Command::new("/opt/gh/bin/tool").status();
    String::from("gh pr create runs in the effect executor; glab too")
}

pub fn own_binary() -> std::io::Result<std::process::ExitStatus> {
    Command::new(BIN).arg("push").status()
}
