//! git commands that are not a push.

use std::process::Command;

pub fn fetch() -> std::io::Result<std::process::ExitStatus> {
    Command::new("git").args(["fetch", "origin"]).status()
}

pub fn credential() -> std::io::Result<std::process::Output> {
    Command::new("git").args(["credential", "fill"]).output()
}

pub fn stash() -> std::io::Result<std::process::ExitStatus> {
    let mut cmd = Command::new("git");
    cmd.args(["stash", "push", "--include-untracked"]);
    cmd.status()
}

pub fn push_url() -> std::io::Result<std::process::ExitStatus> {
    Command::new("git").args(["remote", "set-url", "--push", "origin", "none"]).arg("--push-option").status()
}

pub fn shell_fetch() -> std::io::Result<std::process::ExitStatus> {
    Command::new("sh").args(["-c", "git fetch && echo pushed"]).status()
}
