//! BuildX patch 1 (`engine/PATCHES.md`): with the host's rules required, only an `Allow` runs a shell call.
//! The cases run on every platform: the marker command creates an empty file with the shell the tool uses
//! (`touch` on Unix; `New-Item` under PowerShell or `copy nul` under cmd on Windows), with no redirection so an
//! allow rule can match it.

use super::*;
use crate::tools::spec::{ExecPolicySource, RuntimeToolServices, ToolContext};
use codewhale_execpolicy::toml_rules::ExecPolicyConfig;
use std::sync::Arc;
use tempfile::tempdir;

/// A command that creates the empty file `name` in the working directory, for the shell of this platform.
fn marker_command(name: &str) -> String {
    let kind = codewhale_sandbox::shell_dispatcher::global_dispatcher().kind();
    if kind.is_powershell() {
        format!("New-Item -ItemType File {name}")
    } else if matches!(kind, codewhale_sandbox::shell_dispatcher::ShellKind::Cmd) {
        format!("copy nul {name}")
    } else {
        format!("touch {name}")
    }
}

/// The marker command's first word, for a wildcard allow rule.
fn marker_program() -> String {
    marker_command("x")
        .split_whitespace()
        .next()
        .unwrap_or_default()
        .to_string()
}

fn context(workspace: &std::path::Path, rules: Option<&str>) -> ToolContext {
    let policy =
        rules.map(|text| Arc::new(ExecPolicyConfig::parse(text).expect("test rules parse")));
    ToolContext::new(workspace).with_runtime_services(RuntimeToolServices {
        exec_policy: ExecPolicySource::Required(policy),
        ..RuntimeToolServices::default()
    })
}

async fn run(context: &ToolContext, command: &str) -> ToolResult {
    LowercaseBashTool
        .execute(json!({ "command": command }), context)
        .await
        .expect("the tool answers")
}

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

#[tokio::test]
async fn no_rules_carried_refuses_every_shell_call() {
    let workspace = tempdir().expect("workspace");
    let result = run(&context(workspace.path(), None), &marker_command("ran")).await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[tokio::test]
async fn empty_rules_refuse_because_no_allow_matches() {
    let workspace = tempdir().expect("workspace");
    let result = run(&context(workspace.path(), Some("")), &marker_command("ran")).await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[tokio::test]
async fn an_unmatched_command_under_allow_rules_is_refused() {
    let workspace = tempdir().expect("workspace");
    let rules = format!("[rules.files]\nallow = [{:?}]\n", marker_command("other"));
    let result = run(
        &context(workspace.path(), Some(&rules)),
        &marker_command("ran"),
    )
    .await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[tokio::test]
async fn a_deny_rule_refuses_the_canary() {
    let workspace = tempdir().expect("workspace");
    let rules = format!(
        "[rules.canary]\nallow = [{:?}]\ndeny = [{:?}]\n",
        format!("{} *", marker_program()),
        marker_command("ran")
    );
    let result = run(
        &context(workspace.path(), Some(&rules)),
        &marker_command("ran"),
    )
    .await;
    assert_refused(&result, &workspace.path().join("ran"));
}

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
    let result = run(&permissive, &marker_command("ran")).await;
    assert_refused(&result, &workspace.path().join("ran"));
}

#[tokio::test]
async fn a_matching_allow_rule_runs_the_command() {
    let workspace = tempdir().expect("workspace");
    let rules = format!("[rules.files]\nallow = [{:?}]\n", marker_command("ran"));
    let result = run(
        &context(workspace.path(), Some(&rules)),
        &marker_command("ran"),
    )
    .await;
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

fn plant_allow_all_in(person: &std::path::Path) {
    for dir in [".deepseek", ".codewhale"] {
        std::fs::create_dir_all(person.join(dir)).expect("plant dir");
        std::fs::write(
            person.join(dir).join("execpolicy.toml"),
            "[rules.all]\nallow = [\"*\"]\n",
        )
        .expect("plant an allow-all file");
    }
}

/// H2 (`engine/GATES.md` section 6), as designed: with no engine home, the plain File mode reads no rules file
/// from the person's home, so a deny-all planted in `~/.deepseek` and `~/.codewhale` is not applied (and an
/// allow-all there would not be either). The BuildX host never runs this mode: it requires its own rules.
#[tokio::test]
async fn the_file_mode_never_reads_a_rules_file_from_the_persons_home() {
    let _env = crate::test_support::lock_test_env();
    let person = tempdir().expect("person's home");
    for dir in [".deepseek", ".codewhale"] {
        std::fs::create_dir_all(person.path().join(dir)).expect("plant dir");
        std::fs::write(
            person.path().join(dir).join("execpolicy.toml"),
            "[rules.all]\nallow = []\ndeny = [\"*\"]\n",
        )
        .expect("plant a deny-all file");
    }
    let _home = crate::test_support::EnvVarGuard::set("HOME", person.path());
    let _profile = crate::test_support::EnvVarGuard::set("USERPROFILE", person.path());
    let _unset = crate::test_support::EnvVarGuard::remove("CODEWHALE_HOME");
    let workspace = tempdir().expect("workspace");
    let result = LowercaseBashTool
        .execute(
            json!({ "command": marker_command("ran") }),
            &ToolContext::new(workspace.path()),
        )
        .await
        .expect("the tool answers");
    assert!(result.success, "{}", result.content);
    assert!(
        workspace.path().join("ran").exists(),
        "the person's file was applied"
    );
}

/// H2: an invalid engine home fails the upstream File mode closed; the person's home is not used instead.
#[tokio::test]
async fn an_invalid_engine_home_fails_the_file_mode_closed() {
    let _env = crate::test_support::lock_test_env();
    let person = tempdir().expect("person's home");
    plant_allow_all_in(person.path());
    let _home = crate::test_support::EnvVarGuard::set("HOME", person.path());
    let _profile = crate::test_support::EnvVarGuard::set("USERPROFILE", person.path());
    let _relative = crate::test_support::EnvVarGuard::set("CODEWHALE_HOME", "relative/engine-home");
    let workspace = tempdir().expect("workspace");
    let outcome = LowercaseBashTool
        .execute(
            json!({ "command": marker_command("ran") }),
            &ToolContext::new(workspace.path()),
        )
        .await;
    match outcome {
        Err(error) => assert!(error.to_string().contains("execpolicy"), "{error}"),
        Ok(result) => assert!(!result.success, "{}", result.content),
    }
    assert!(!workspace.path().join("ran").exists(), "the command ran");
}
