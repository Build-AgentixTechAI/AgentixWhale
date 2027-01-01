use std::process::Command as Process;

const GIT: &str = "git";

pub fn publish() {
    let _ = Process::new(GIT).args(["push"]).status(); // VIOLATION: git-push
    let git = String::from("ignored");
    let program = "git";
    let _ = Process::new(&program).arg("push").status(); // VIOLATION: git-push
    let _ = git;
}
