//! An upstream crate that runs git, not the engine.

pub fn git() -> std::process::Command {
    std::process::Command::new("git")
}
