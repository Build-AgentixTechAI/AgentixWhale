use std::process::Command;

pub fn publish(dir: &str) -> std::io::Result<std::process::ExitStatus> {
    let mut cmd = Command::new("git");
    cmd.current_dir(dir);
    cmd.arg("push"); // VIOLATION: git-push
    let mut again = Command::new("git");
    again.current_dir(dir).env("GIT_TERMINAL_PROMPT", "0").args(["push", "--tags"]); // VIOLATION: git-push
    let mut branch = Command::new("git");
    branch.args(["push", "origin", "stash"]); // VIOLATION: git-push
    let _ = (again.status(), branch.status());
    cmd.status()
}
