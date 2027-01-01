//! Decoding: serde builds the value from bytes the orchestrator sent.
pub fn decode(text: &str, value: serde_json::Value) -> anyhow::Result<()> {
    let start = serde_json::from_str::<StepStart>(text)?;
    let check: CheckRun = serde_json::from_value(value.clone())?;
    let effect = EffectPerform::deserialize(value.clone())?;
    let other = serde_json::from_value::<StepCancel>(value)?;
    accept(start, check, effect, other);
    Ok(())
}

pub fn route(frame: &CommandFrame) -> Route {
    match frame {
        CommandFrame { kind: "step.start", .. } => Route::Step,
        CommandFrame { r#type: "command", kind } if kind.is_empty() => Route::Empty,
        _ => Route::Other,
    }
}
