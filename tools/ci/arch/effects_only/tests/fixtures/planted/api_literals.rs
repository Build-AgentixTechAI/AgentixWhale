pub const URLS: [&str; 7] = [
    "https://api.github.com/graphql", // VIOLATION: code-host-api
    "/repos/{owner}/{repo}/pulls/{number}", // VIOLATION: code-host-api
    "https://gitlab.example/api/v4/projects/42/merge_requests", // VIOLATION: code-host-api
    "/repos/o/r/issues/7/comments", // VIOLATION: code-host-api
    "/repos/o/r/actions/runs/9/rerun", // VIOLATION: code-host-api
    "/api/v4/projects/1/jobs", // VIOLATION: code-host-api
    "/projects/1/pipelines/3/retry", // VIOLATION: code-host-api
];
