//! True negatives: buildx-engine.exe and codewhale named, never started. Nothing here may be reported.
//! host-session starts buildx-engine.exe; codewhale runs inside it.

use std::process::Command;

/// Asks host-session to start `buildx-engine.exe` (see Command::new("buildx-engine.exe") there).
#[doc = "buildx-engine.exe is started by host-session only"]
pub struct Handle;

const PRODUCT: &str = "codewhale";
const LOG_PREFIX: &str = "buildx-engine:";

fn mentions(name: &str, id: u32) {
    // let _ = Command::new("buildx-engine.exe");
    /* Command::new("codewhale") */
    tracing::info!("starting buildx-engine.exe for session {id}");
    println!("{PRODUCT} {LOG_PREFIX} codewhale");
    let message = "buildx-engine exited with code 3";
    let label = format!("codewhale {}", id);
    if name == "buildx-engine.exe" {
        eprintln!("{message} {label}");
    }
    let _ = Command::new("git").arg("buildx-engine.exe").arg(PRODUCT);
    let _ = (Handle, "codewhale");
}
