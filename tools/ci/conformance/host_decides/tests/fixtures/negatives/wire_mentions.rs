//! The wire names in comments, log strings and decoding comparisons. On step.start the host runs the step;
//! a check.run is answered by check.result.
pub fn route(msg: &serde_json::Value, kind: &str) -> Route {
    tracing::info!("received step.start for {}", msg["command_id"]);
    tracing::debug!(kind = "check.run", "dispatching");
    if msg["kind"] == "check.run" {
        return Route::Check;
    }
    if msg.get("kind").and_then(|k| k.as_str()) == Some("effect.perform") {
        return Route::Effect;
    }
    match kind {
        "step.start" => Route::Step,
        "check.run" => Route::Check,
        _ => Route::Unknown,
    }
}
