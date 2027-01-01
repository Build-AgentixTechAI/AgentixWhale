use std::process::Command;

pub fn publish() {
    let _ = Command::new("sh").args(["-c", "cd /work && git push origin HEAD"]).status(); // VIOLATION: git-push
}
