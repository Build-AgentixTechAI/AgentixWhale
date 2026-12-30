use octocrab::Octocrab; // VIOLATION: client-crate octocrab

pub fn client(token: String) -> Octocrab {
    let _ = gitlab::GitlabBuilder::new("gitlab.example", "t"); // VIOLATION: client-crate gitlab
    Octocrab::builder().personal_token(token).build().unwrap()
}
