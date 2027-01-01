use gix::remote::Direction;

pub fn connect(remote: &gix::Remote<'_>) {
    let _ = remote.connect(Direction::Push); // VIOLATION: git-push
}
