pub fn publish(repo: &git2::Repository) -> Result<(), git2::Error> {
    let mut opts = git2::PushOptions::new(); // VIOLATION: git-push
    let mut remote = repo.find_remote("origin")?;
    remote.push(&["refs/heads/main:refs/heads/main"], Some(&mut opts))?; // VIOLATION: git-push
    repo.find_remote("backup")?.push(&["refs/heads/main"], None)?; // VIOLATION: git-push
    git2::Remote::push(&mut remote, &["refs/heads/x"], None) // VIOLATION: git-push
}
