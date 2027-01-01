//! BuildX patch 3 (`engine/PATCHES.md`): the spill root follows the explicit engine home only.

use super::*;
use crate::test_support::{EnvVarGuard, lock_test_env};

#[test]
fn the_spill_root_is_never_under_the_persons_home() {
    let _env = lock_test_env();
    let _spill = TEST_SPILLOVER_GUARD
        .lock()
        .unwrap_or_else(|err| err.into_inner());
    let prior = set_test_spillover_root(None);
    let person = tempfile::tempdir().expect("person's home");
    for dir in [".codewhale", ".deepseek"] {
        std::fs::create_dir_all(person.path().join(dir).join(SPILLOVER_DIR_NAME)).expect("plant");
    }
    let _home = EnvVarGuard::set("HOME", person.path());
    let _profile = EnvVarGuard::set("USERPROFILE", person.path());

    let _unset = EnvVarGuard::remove("CODEWHALE_HOME");
    assert_eq!(
        spillover_root(),
        None,
        "no engine home: no spill, never ~/.codewhale or ~/.deepseek"
    );

    let engine = tempfile::tempdir().expect("engine home");
    let _set = EnvVarGuard::set("CODEWHALE_HOME", engine.path());
    let root = spillover_root().expect("spill root under the engine home");
    assert_eq!(root, engine.path().join(SPILLOVER_DIR_NAME));
    assert!(!root.starts_with(person.path()));
    set_test_spillover_root(prior);
}
