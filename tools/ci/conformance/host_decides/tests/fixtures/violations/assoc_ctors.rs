//! Associated fns that build a command: from, try_from, new*, with_*, from*, builder, default, qualified paths.
pub fn make(id: String, value: Value) -> anyhow::Result<Vec<Command>> {
    let a = StepStart::from(id.clone()); // VIOLATION
    let b = CheckRun::try_from(value.clone())?; // VIOLATION
    let c = <StepStart>::default(); // VIOLATION
    let d = EffectPerform::new_for(id.clone()); // VIOLATION
    let e = StepCancel::with_step(id.clone()); // VIOLATION
    let f = ServiceStart::from_spec(spec()); // VIOLATION
    let g = <contract::CheckRun as Default>::default(); // VIOLATION
    let h = <StepSteer as From<String>>::from(id); // VIOLATION
    Ok(collect(a, b, c, d, e, f, g, h))
}
