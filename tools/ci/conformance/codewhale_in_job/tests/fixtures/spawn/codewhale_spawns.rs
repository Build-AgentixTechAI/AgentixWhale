//! Planted: starting the upstream codewhale binary by name. Lines marked VIOLATION must be reported.

use std::path::Path;
use std::process::Command;

const CLI: &str = "codewhale";

fn start(dir: &Path) {
    let _ = Command::new("codewhale").arg("exec"); // VIOLATION
    let _ = Command::new(dir.join("codewhale.exe")); // VIOLATION
    let _ = Command::new(CLI); // VIOLATION
    let _ = tokio::process::Command::new("/usr/local/bin/codewhale"); // VIOLATION
}
