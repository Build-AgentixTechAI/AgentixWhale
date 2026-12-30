//! Constructing event and result types is what the host does.
pub fn answer(step_id: String) -> Vec<serde_json::Value> {
    let started = StepStarted { step_id: step_id.clone(), at: now() };
    let result = CheckResult { check_id: step_id.clone(), passed: true };
    let ack = CommandAck { command_id: step_id.clone(), accepted: true };
    let finished = StepFinished::new(step_id.clone());
    let state = ServiceState::default();
    vec![
        json!({"type": "event", "kind": "step.started", "step_id": step_id}),
        json!({"type": "command_ack", "command_id": ack.command_id}),
        to_value(started, result, finished, state),
    ]
}
