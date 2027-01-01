use std::process::Command;

const GH: &str = "gh";

pub fn pull_request(branch: &str) {
    let _ = Command::new("gh").args(["pr", "create", "--head", branch]).status(); // VIOLATION: code-host-cli gh
    let _ = std::process::Command::new("/usr/local/bin/gh") // VIOLATION: code-host-cli gh
        .args(["run", "rerun", "42"])
        .status();
    let _ = Command::new(GH).arg("--version").status(); // VIOLATION: code-host-cli gh
}

pub fn merge_request() {
    let program = "glab";
    let mut cmd = Command::new(&program); // VIOLATION: code-host-cli glab
    cmd.args(["mr", "note", "7", "--message", "done"]);
    let _ = tokio::process::Command::new("glab.exe").arg("auth").arg("status"); // VIOLATION: code-host-cli glab
    let _ = cmd.status();
}
