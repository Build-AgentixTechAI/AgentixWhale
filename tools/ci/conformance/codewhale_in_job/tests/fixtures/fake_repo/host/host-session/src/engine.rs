//! The engine spawn as host-session does it: allowed there, a violation anywhere else in host/.

use std::path::Path;
use std::process::Command;

pub fn start(dir: &Path) -> std::io::Result<std::process::Child> {
    Command::new(dir.join("buildx-engine.exe")).arg("--stdio").spawn()
}
