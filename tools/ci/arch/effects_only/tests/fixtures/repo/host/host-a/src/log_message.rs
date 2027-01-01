//! "git push" in a log message string, with no Command, is not a call site.

pub fn report(done: bool) -> String {
    let word = "push";
    if done {
        format!("git push finished ({word})")
    } else {
        String::from("waiting for git push from the effect executor")
    }
}
