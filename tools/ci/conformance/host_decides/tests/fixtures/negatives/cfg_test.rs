//! Unit tests may play the orchestrator (D-IMP-71 allows that for dev-dependencies too).
pub fn run(cmd: Command) -> Outcome {
    execute(cmd)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn runs_a_step() {
        let start = StepStart { step_id: "s1".into(), session: Session::default() };
        let check = CheckRun::default();
        let frame = json!({"type": "command", "kind": "check.run"});
        assert_eq!(run(Command::StepStart(start)), Outcome::Done);
    }
}
