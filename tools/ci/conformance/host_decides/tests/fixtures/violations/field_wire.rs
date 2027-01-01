//! A wire value set as the `type` or `kind` field of a frame built by hand.
pub fn frame(id: String) -> CommandFrame {
    let ack = AckFrame { kind: "step.started".into(), id: id.clone() };
    let check = CommandFrame { kind: "check.run".into(), id: id.clone(), payload: Value::Null }; // VIOLATION
    let wrapped = Envelope { r#type: "command", body: ack }; // VIOLATION
    CommandFrame {
        id,
        kind: String::from("step.start"), // VIOLATION
        payload: Value::Null,
    }
}
