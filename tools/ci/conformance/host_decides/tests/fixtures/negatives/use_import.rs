//! Imports and type positions.
use contract::StepStart;
use contract::{CheckRun, EffectPerform};
use contract::commands::StepSteer as Steer;

pub struct Inbox {
    pub pending: Vec<StepStart>,
    pub checks: std::collections::VecDeque<CheckRun>,
}

pub type Effect = EffectPerform;

pub fn steer(s: Steer) -> Option<Steer> {
    Some(s)
}

impl From<StepStart> for Inbox {
    fn from(start: StepStart) -> Self {
        Self { pending: vec![start], checks: Default::default() }
    }
}
