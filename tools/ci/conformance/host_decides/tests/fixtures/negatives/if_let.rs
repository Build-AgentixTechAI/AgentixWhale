//! if let, while let and let patterns over decoded commands.
pub fn check(cmd: Command, start: StepStart) {
    if let Command::CheckRun(c) = cmd {
        run(c);
    }
    if let Command::StepStart { step_id, .. } = other() {
        log_id(step_id);
    }
    let StepStart { session, step_id } = start;
    while let Some(CheckRun { check_id }) = queue.pop() {
        run_id(check_id);
    }
    for StepResume { step_id, attempt } in resumes {
        resume(step_id, attempt);
    }
}
