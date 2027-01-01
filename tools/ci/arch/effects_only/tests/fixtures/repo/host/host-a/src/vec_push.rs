//! Vec::push, even on a list of remotes, and a bare github.com literal are not code-host calls.

pub struct Remotes {
    remotes: Vec<String>,
}

impl Remotes {
    pub fn add(&mut self, remote: String) {
        let mut seen = Vec::new();
        seen.push(1);
        self.remotes.push(remote.clone());
        let mut remotes = Vec::new();
        remotes.push(remote);
        let _ = (seen, remotes, "https://github.com/agentix/whale");
    }
}
