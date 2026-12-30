use std::process::Command;

pub fn publish(branch: &str) {
    let status = Command::new("git")
        .arg("-C")
        .arg("/work")
        .arg("push") // VIOLATION: git-push
        .arg(branch)
        .status();
    let _ = status;
}
