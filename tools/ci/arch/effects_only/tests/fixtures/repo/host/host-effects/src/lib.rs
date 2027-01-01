//! The effect executor: the one place that may call the code host (R6, 02#31).

use std::process::Command;

pub fn push(branch: &str) -> std::io::Result<std::process::ExitStatus> {
    Command::new("git").args(["push", "origin", branch]).status()
}

pub fn rerun_ci(run: &str) -> std::io::Result<std::process::ExitStatus> {
    Command::new("gh").args(["run", "rerun", run]).status()
}

pub fn note(mr: &str) -> std::io::Result<std::process::ExitStatus> {
    Command::new("glab").args(["mr", "note", mr]).status()
}

pub fn open_pull_request(owner: &str, repo: &str) -> String {
    let _ = octocrab::instance();
    format!("https://api.github.com/repos/{owner}/{repo}/pulls")
}
