pub fn publish(dir: &str) {
    let _ = std::process::Command::new("git").args(["push", "origin", "main"]).status(); // VIOLATION: git-push
    let _ = tokio::process::Command::new("git").args(&["-C", dir, "push"]); // VIOLATION: git-push
    let _ = ::std::process::Command::new("/usr/bin/git")
        .args(vec![
            "push", // VIOLATION: git-push
            "--force-with-lease",
        ])
        .status();
}
