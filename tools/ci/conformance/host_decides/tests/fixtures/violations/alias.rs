//! An imported alias does not hide the type.
use contract::StepStart as Start;
type Check = contract::CheckRun;

pub fn build() -> (Start, Check) {
    let s = Start { step_id: "s1".into() }; // VIOLATION
    let c = Check::default(); // VIOLATION
    (s, c)
}
