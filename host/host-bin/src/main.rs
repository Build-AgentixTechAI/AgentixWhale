//! `buildx-host`: BuildX's host process for the Codewhale engine.
//!
//! Task 02#1 gives it one mode only, `--version`. Every other argument list
//! is a usage error with a non-zero exit; the other modes come with later tasks.

use std::io::Write;
use std::process::ExitCode;

/// Exit code for a usage error (BSD `EX_USAGE`).
const EXIT_USAGE: u8 = 64;

/// Reason code printed with a usage error.
const REASON_USAGE: &str = "usage_error";

const USAGE: &str = "usage: buildx-host --version";

/// What the arguments ask for.
#[derive(Debug, PartialEq, Eq)]
enum Command {
    Version,
    Usage(String),
}

fn parse<I: IntoIterator<Item = std::ffi::OsString>>(args: I) -> Command {
    let args: Vec<_> = args.into_iter().collect();
    match args.as_slice() {
        [only] if only == "--version" => Command::Version,
        [] => Command::Usage("no arguments".to_owned()),
        [other] => Command::Usage(format!("unknown argument {}", other.to_string_lossy())),
        _ => Command::Usage(format!("expected one argument, got {}", args.len())),
    }
}

fn version_line() -> String {
    format!("buildx-host {}", env!("CARGO_PKG_VERSION"))
}

fn main() -> ExitCode {
    match parse(std::env::args_os().skip(1)) {
        Command::Version => {
            let mut out = std::io::stdout().lock();
            if writeln!(out, "{}", version_line()).is_err() {
                return ExitCode::FAILURE;
            }
            ExitCode::SUCCESS
        }
        Command::Usage(why) => {
            let _ = writeln!(std::io::stderr(), "error[{REASON_USAGE}]: {why}\n{USAGE}");
            ExitCode::from(EXIT_USAGE)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(list: &[&str]) -> Vec<std::ffi::OsString> {
        list.iter().map(Into::into).collect()
    }

    #[test]
    fn version_flag_is_the_only_accepted_mode() {
        assert_eq!(parse(args(&["--version"])), Command::Version);
    }

    #[test]
    fn anything_else_is_a_usage_error() {
        for case in [&[][..], &["-V"], &["--help"], &["--version", "x"], &["run"]] {
            assert!(matches!(parse(args(case)), Command::Usage(_)), "{case:?}");
        }
    }

    #[test]
    fn version_line_names_the_binary_and_workspace_version() {
        assert_eq!(
            version_line(),
            format!("buildx-host {}", env!("CARGO_PKG_VERSION"))
        );
    }
}
