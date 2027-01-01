//! Struct patterns in match arms, with a rest, without one, nested, with a guard, in an or-pattern.
pub fn plan(cmd: &Command) -> u32 {
    match cmd {
        Command::StepStart(StepStart { step_id, .. }) => step_id.len() as u32,
        Command::StepCancel(StepCancel { step_id }) => step_id.len() as u32,
        Command::CheckRun(CheckRun { check_id, attempt }) if *attempt > 1 => 2,
        Command::ServiceStart(ServiceStart { service_id, spec })
        | Command::ServiceStop(ServiceStart { service_id, spec }) => 3,
        _ => 0,
    }
}

pub fn first(start: &StepStart) -> &str {
    match start {
        StepStart { step_id, .. } => step_id,
    }
}

pub fn pair(p: (StepStart, u8)) -> u8 {
    match p {
        (StepStart { step_id }, 1) => 1,
        [CheckRun { check_id }, rest @ ..] => 2,
        _ => 0,
    }
}
