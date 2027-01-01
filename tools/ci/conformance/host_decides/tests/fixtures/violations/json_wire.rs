//! Commands built as JSON with the wire name as the message type.
pub fn frames(id: &str) -> Vec<serde_json::Value> {
    let start = json!({"type": "step.start", "step_id": id}); // VIOLATION
    let check = json!({
        "kind": "check.run", // VIOLATION
        "check_id": id,
    });
    let frame = json!({"type": "command", "kind": "effect.perform"}); // VIOLATION
    let mut map = serde_json::Map::new();
    map.insert("type".to_string(), Value::String("step.cancel".into())); // VIOLATION
    map.insert("kind".into(), json!("service.start")); // VIOLATION
    let raw: Value = serde_json::from_str(r#"{"kind":"check.run","check_id":"c1"}"#).unwrap(); // VIOLATION
    let escaped = "{\"type\": \"step.resume\"}"; // VIOLATION
    vec![start, check, frame, Value::Object(map), raw, escaped.into()]
}
