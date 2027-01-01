//! Struct literals in expression position: a let, a match arm value, a struct update, a return value.
pub fn build(kind: Kind, id: String) -> Command {
    let effect = EffectPerform { effect_id: id.clone(), request: Request::default() }; // VIOLATION
    let out = match kind {
        Kind::Check => Command::CheckRun(CheckRun { check_id: id.clone(), ..Default::default() }), // VIOLATION
        Kind::Cancel => Command::StepCancel(contract::StepCancel { step_id: id }), // VIOLATION
    };
    send(effect);
    out
}

pub fn make() -> ServiceStart {
    ServiceStart { service_id: "db".into(), spec: Spec::Postgres } // VIOLATION
}

pub fn branch(x: bool) -> Command {
    if x { Command::StepStart(StepStart { step_id: "s".into() }) } else { Command::Noop } // VIOLATION
}

pub fn guarded(ok: bool) -> bool {
    if accept(CheckRun { check_id: "c".into() }) { return true; } // VIOLATION
    match ok { true if ok => send(StepStart { step_id: "t".into() }), _ => false } // VIOLATION
}
