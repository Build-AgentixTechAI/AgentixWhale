//! `git push` in comments and doc comments is not a call site.
//!
//! ```no_run
//! std::process::Command::new("git").arg("push").status().unwrap();
//! ```

// git push origin main, then octocrab::instance() and https://api.github.com/repos/o/r/pulls.
/* Command::new("git").args(["push", "origin"]) in a block comment, /* nested */ too. */

/// Asks the effect executor to run git push; never runs it here.
pub fn request_push() -> &'static str {
    "effect.perform"
}
