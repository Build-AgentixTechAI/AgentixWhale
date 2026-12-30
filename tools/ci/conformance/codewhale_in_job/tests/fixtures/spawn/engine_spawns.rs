//! Planted: every way the rule knows to start buildx-engine. Lines marked VIOLATION must be reported.

use std::path::{Path, PathBuf};
use std::process::Command as Proc;

type Cmd = tokio::process::Command;

const ENGINE: &str = "buildx-engine.exe"; // VIOLATION
pub(crate) static ENGINE_BIN: &str = "bin/buildx-engine"; // VIOLATION

fn direct() {
    let _ = std::process::Command::new("buildx-engine.exe").spawn(); // VIOLATION
    let _ = tokio::process::Command::new("buildx-engine"); // VIOLATION
    let _ = Command::new(r"C:\tools\buildx-engine.exe"); // VIOLATION
    let _ = Command::new(PathBuf::from("buildx-engine.exe")); // VIOLATION
    let _ = Command::new(format!("{}/buildx-engine.exe", "dir")); // VIOLATION
}

fn aliases() {
    let _ = Proc::new("buildx-engine"); // VIOLATION
    let _ = Cmd::new("buildx-engine.exe"); // VIOLATION
}

fn through_names(dir: &Path) {
    let exe = dir.join("buildx-engine.exe"); // VIOLATION
    let _ = Command::new(&exe);
    let _ = Command::new(ENGINE); // VIOLATION
    let other = dir.join(ENGINE_BIN); // VIOLATION
    let name = String::from("buildx-engine"); // VIOLATION
    let mut path = PathBuf::from("/opt");
    let _ = path.with_file_name("buildx-engine.exe"); // VIOLATION
    let _ = (other, name, path);
}

#[cfg(test)]
mod tests {
    #[test]
    fn spawns_the_engine_in_a_test() {
        let _ = std::process::Command::new("buildx-engine.exe").output(); // VIOLATION
    }
}
