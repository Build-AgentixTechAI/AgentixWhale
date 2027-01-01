//! BuildX patch 1 (`engine/PATCHES.md`): once the host requires its rules for the process, a shell call
//! whose context was built without them (the upstream `File` default, as a runtime-thread manager or a
//! fleet worker builds it) is refused. Its own test binary, because the latch is process-wide.

use codewhale_engine::tools::shell::LowercaseBashTool;
use codewhale_engine::tools::spec::{
    ExecPolicySource, RuntimeToolServices, ToolContext, ToolSpec, host_exec_policy_required,
    require_host_exec_policy,
};
use serde_json::json;

/// A command that creates the empty file `name`, for the shell of this platform (no redirection).
fn marker_command(name: &str) -> String {
    #[cfg(windows)]
    {
        if codewhale_sandbox::shell_dispatcher::global_dispatcher()
            .kind()
            .is_powershell()
        {
            return format!("New-Item -ItemType File {name}");
        }
        format!("copy nul {name}")
    }
    #[cfg(not(windows))]
    {
        format!("touch {name}")
    }
}

#[tokio::test]
async fn after_the_host_requires_rules_a_context_built_without_them_is_refused() {
    let workspace = tempfile::tempdir().expect("workspace");
    let default_context = ToolContext::new(workspace.path());
    assert!(matches!(
        default_context.runtime.exec_policy,
        ExecPolicySource::File
    ));

    // Positive control: before the latch, upstream's File mode with no rules file runs the command.
    let before = LowercaseBashTool
        .execute(
            json!({ "command": marker_command("before") }),
            &default_context,
        )
        .await
        .expect("the tool answers");
    assert!(before.success, "{}", before.content);
    assert!(workspace.path().join("before").exists());

    require_host_exec_policy();
    assert!(host_exec_policy_required());
    let rebuilt =
        ToolContext::new(workspace.path()).with_runtime_services(RuntimeToolServices::default());
    for context in [&default_context, &rebuilt] {
        let result = LowercaseBashTool
            .execute(json!({ "command": marker_command("after") }), context)
            .await
            .expect("the tool answers");
        assert!(!result.success, "{}", result.content);
        assert!(
            result.content.starts_with("BLOCKED: execpolicy"),
            "{}",
            result.content
        );
    }
    assert!(
        !workspace.path().join("after").exists(),
        "a refused command ran"
    );
}
