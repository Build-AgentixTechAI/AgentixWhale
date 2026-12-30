//! Matching on decoded commands by variant: the host executes what it was sent.
use contract::{CheckRun, Command, StepStart};

pub fn dispatch(cmd: Command) -> Outcome {
    match cmd {
        Command::StepStart(s) => run_step(s),
        Command::CheckRun(c) => run_check(c),
        Command::EffectPerform(e) => perform(e),
        _ => Outcome::Ignored,
    }
}
