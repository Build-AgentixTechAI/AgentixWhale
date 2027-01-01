//! BuildX patch 1 (`engine/PATCHES.md`): with the host's rules required, only an `Allow` runs a shell call.

use super::*;
#[cfg(unix)]
use crate::tools::spec::{ExecPolicySource, RuntimeToolServices, ToolContext};
use codewhale_execpolicy::toml_rules::ExecPolicyConfig;
#[cfg(unix)]
use std::sync::Arc;
use tempfile::tempdir;

#[cfg(unix)]
fn context(workspace: &std::path::Path, rules: Option<&str>) -> ToolContext {
    let policy =
        rules.map(|text| Arc::new(ExecPolicyConfig::parse(text).expect("test rules parse")));
    ToolContext::new(workspace).with_runtime_services(RuntimeToolServices {
        exec_policy: ExecPolicySource::Required(policy),
        ..RuntimeToolServices::default()
    })
}

#[cfg(unix)]
async fn run(context: &ToolContext, command: &str) -> ToolResult {
    LowercaseBashTool
        .execute(json!({ "command": command }), context)
        .await
        .expect("the tool answers")
}

#[cfg(unix)]
fn assert_refused(result: &ToolResult, marker: &std::path::Path) {
    assert!(!result.success, "{}", result.content);
    assert!(
        result.content.starts_with("BLOCKED: execpolicy"),
        "{}",
        result.content
    );
    assert_eq!(
        result.metadata.as_ref().unwrap()["execpolicy"]["decision"],
        "deny"
    );
    assert!(!marker.exists(), "the refused command ran");
}

#[cfg(unix)]
#[tokio::test]
async fn no_rules_carried_refuses_every_shell_call() {
    let workspace = tempdir().expect("workspace");
    let result = run(&context(workspace.path(), None), "touch ran").await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[cfg(unix)]
#[tokio::test]
async fn empty_rules_refuse_because_no_allow_matches() {
    let workspace = tempdir().expect("workspace");
    let result = run(&context(workspace.path(), Some("")), "touch ran").await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[cfg(unix)]
#[tokio::test]
async fn an_unmatched_command_under_allow_rules_is_refused() {
    let workspace = tempdir().expect("workspace");
    let rules = "[rules.files]\nallow = [\"ls\"]\n";
    let result = run(&context(workspace.path(), Some(rules)), "touch ran").await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[cfg(unix)]
#[tokio::test]
async fn a_deny_rule_refuses_the_canary() {
    let workspace = tempdir().expect("workspace");
    let rules = "[rules.canary]\nallow = [\"touch *\"]\ndeny = [\"touch ran\"]\n";
    let result = run(&context(workspace.path(), Some(rules)), "touch ran").await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[cfg(unix)]
#[tokio::test]
async fn the_feature_switch_and_auto_approve_cannot_turn_the_refusal_off() {
    let workspace = tempdir().expect("workspace");
    let mut features = codewhale_runtime::features::Features::with_defaults();
    features.disable(Feature::ExecPolicy);
    let mut permissive = ToolContext::with_auto_approve(workspace.path(), true, true)
        .with_features(features)
        .with_runtime_services(RuntimeToolServices {
            exec_policy: ExecPolicySource::Required(None),
            ..RuntimeToolServices::default()
        });
    permissive.auto_approve = true;
    let result = run(&permissive, "touch ran").await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[cfg(unix)]
#[tokio::test]
async fn a_matching_allow_rule_runs_the_command() {
    let workspace = tempdir().expect("workspace");
    let rules = "[rules.files]\nallow = [\"touch ran\"]\n";
    let result = run(&context(workspace.path(), Some(rules)), "touch ran").await;
    assert!(result.success, "{}", result.content);
    assert!(workspace.path().join("ran").exists());
}

#[test]
fn a_misspelt_key_fails_to_parse() {
    assert!(ExecPolicyConfig::parse("[rules.files]\ndeni = [\"rm\"]\n").is_err());
    assert!(ExecPolicyConfig::parse("rule = {}\n").is_err());
}

#[test]
fn the_rules_file_is_read_only_from_the_explicit_engine_home() {
    let _env = crate::test_support::lock_test_env();
    let person = tempdir().expect("person's home");
    for dir in [".deepseek", ".codewhale"] {
        std::fs::create_dir_all(person.path().join(dir)).expect("plant dir");
        std::fs::write(
            person.path().join(dir).join("execpolicy.toml"),
            "[rules.all]\nallow = [\"*\"]\n",
        )
        .expect("plant an allow-all file");
    }
    let _home = crate::test_support::EnvVarGuard::set("HOME", person.path());
    let _profile = crate::test_support::EnvVarGuard::set("USERPROFILE", person.path());

    let _unset = crate::test_support::EnvVarGuard::remove("CODEWHALE_HOME");
    assert_eq!(
        default_execpolicy_path().expect("no override is fine"),
        None
    );

    let engine = tempdir().expect("engine home");
    let _set = crate::test_support::EnvVarGuard::set("CODEWHALE_HOME", engine.path());
    let path = default_execpolicy_path()
        .expect("valid override")
        .expect("a path");
    assert_eq!(path, engine.path().join("execpolicy.toml"));
    assert!(!path.starts_with(person.path()));
}
