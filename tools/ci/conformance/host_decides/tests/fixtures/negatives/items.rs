//! Definitions, impls and matches! patterns that name command types.
pub enum Decoded {
    StepStart { step_id: String },
    CheckRun(CheckRun),
}

pub trait Execute {
    fn execute(&self) -> Outcome;
}

impl Execute for StepStart {
    fn execute(&self) -> Outcome {
        Outcome::Done
    }
}

impl Execute for contract::CheckRun {
    fn execute(&self) -> Outcome {
        Outcome::Done
    }
}

pub fn is_start(cmd: &Command) -> bool {
    matches!(cmd, Command::StepStart { .. }) || matches!(cmd, Decoded::StepStart { step_id: _ })
}
