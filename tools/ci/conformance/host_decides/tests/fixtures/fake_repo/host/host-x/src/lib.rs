//! A clean fake host crate: it decodes commands, executes them and answers with events.
use contract::{CheckRun, Command, StepStart};

pub fn execute(cmd: Command) -> Vec<Event> {
    match cmd {
        Command::StepStart(StepStart { step_id, .. }) => vec![Event::StepStarted(StepStarted { step_id })],
        Command::CheckRun(c) => vec![Event::CheckResult(CheckResult::passed(c.check_id))],
        _ => Vec::new(),
    }
}
