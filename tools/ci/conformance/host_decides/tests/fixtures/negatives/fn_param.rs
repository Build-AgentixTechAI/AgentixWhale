//! Command types as parameters, parameter patterns and return types are mentions, not constructions.
pub fn handle(c: StepStart) -> Result<StepResult, HostError> {
    execute(c)
}

pub fn handle_pattern(StepStart { step_id, .. }: StepStart) -> String {
    step_id
}

pub fn decoded(frame: &Frame) -> StepStart {
    serde_json::from_value(frame.payload.clone()).expect("decoded")
}

pub fn closure() {
    let ids = starts.iter().map(|StepStart { step_id, .. }: &StepStart| step_id.clone());
}
