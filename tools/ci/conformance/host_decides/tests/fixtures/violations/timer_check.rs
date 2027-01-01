//! A planted timer that starts a check: the host schedules work nobody asked for.
use std::time::Duration;

pub async fn poll_checks(tx: tokio::sync::mpsc::Sender<Command>) {
    let mut every = tokio::time::interval(Duration::from_secs(60));
    loop {
        every.tick().await;
        let run = CheckRun { check_id: next_id(), name: "lint".into() }; // VIOLATION
        let _ = tx.send(Command::CheckRun(run)).await;
    }
}
