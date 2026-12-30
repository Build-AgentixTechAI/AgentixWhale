//! A planted host module that decides: it builds a step.start itself.
use contract::{Command, StepStart};

pub fn next_step(plan: &Plan) -> Command {
    let start = StepStart { // VIOLATION
        step_id: plan.next_id(),
        session: plan.session(),
    };
    Command::StepStart(start)
}
