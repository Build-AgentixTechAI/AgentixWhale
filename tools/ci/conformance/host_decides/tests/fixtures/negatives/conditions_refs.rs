//! Unit-like variants compared in conditions, and reference return and impl types before a body.
pub fn kind_of(k: CommandKind, state: &State) -> u8 {
    if k == CommandKind::StepStart {
        return 1;
    }
    while state.next() == Some(CommandKind::CheckRun) {
        state.skip();
    }
    0
}

impl State {
    pub fn current(&self) -> &StepStart {
        &self.start
    }

    pub fn current_mut(&mut self) -> &mut CheckRun {
        &mut self.check
    }
}

impl<'a> Execute for &'a StepStart {
    fn execute(&self) -> Outcome {
        Outcome::Done
    }
}
