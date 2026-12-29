---
name: session-bootstrap
description: Diagnose ACA cloud coding session startup, missing dependencies or the Claude Code SessionStart hook.
---

# ACA session bootstrap

Read `scripts/bootstrap-cloud.sh` at the project root. It is the ACA setup
script. The toolkit's own cloud installer and coordinator hooks are separate.

For a local checkout follow `docs/SETUP.md`. To diagnose the cloud setup
without installing packages, run this from the repository root. The exit
hook records an audit event even in check mode, so give it a private directory
on a development machine.

```bash
audit_dir=$(mktemp -d) && ACA_BOOTSTRAP_AUDIT_DIR="$audit_dir" bash ./scripts/bootstrap-cloud.sh --check
```

Read the warnings as well as the exit status. In a cloud session, check the
configured audit directory is writable and private before running the full
script. Keep production audit settings intact. For an MCP startup problem,
verify that the checkout has an executable `.venv/bin/aca-mcp` and consult
`docs/AGENT_SETUP.md` before changing any client settings.
