//! Constructor calls on command types.
pub fn make(id: String) -> Vec<Command> {
    let start = StepStart::new(id.clone()); // VIOLATION
    let check = CheckRun::default(); // VIOLATION
    let effect = EffectPerform::builder().effect_id(id).build(); // VIOLATION
    let steer = <StepSteer as Default>::default(); // VIOLATION
    let resume = maybe.unwrap_or_else(StepResume::default); // VIOLATION
    collect(start, check, effect, steer, resume)
}
