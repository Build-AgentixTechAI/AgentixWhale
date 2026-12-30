//! A command literal wrapped in the Command enum or a collection.
pub fn decide(tx: &Sender) {
    tx.send(Command::StepStart(StepStart { step_id: "s1".into() })); // VIOLATION
    let queue = vec![CheckRun { check_id: "c1".into() }]; // VIOLATION
    tx.send_all(queue);
}

pub fn tuple() -> (StepStart, Outer) {
    (StepStart { step_id: "s2".into() }, Outer { inner: CheckRun { check_id: "c2".into() }, n: 1 }) // VIOLATION
}
