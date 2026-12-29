---
name: aca-deployment
description: Check ACA production health on GX-10, plan a release, or follow the Podman and systemd update and rollback runbook on that host.
---

# Deploy ACA on GX-10

Start at the repository root. Read `docs/GX10_HANDOFF.md` for host context,
`docs/CASE_STUDIES.md` (GX-10 production bring-up) for failure modes and
`docs/runbooks/gx10-update.md` for the current procedure and one-time steps.
For first installation use `docs/GX10_PODMAN_SETUP.md`.

## Status or planning

- From a workstation, check the target revision and CI with
  `gh run list --branch main --limit 3`. Check the actual commit on the host
  with `git -C /opt/aca rev-parse HEAD`.
- On GX-10, use `sudo make -C /opt/aca/deploy/gx10 status` and, for failures,
  `sudo make -C /opt/aca/deploy/gx10 logs`. Redact sensitive output.
- Report what was verified, any degraded units, the backup and rollback
  requirements and the downtime window. Stop here for a status or plan request.

## Authorized update

Confirm the host, green target commit, downtime window and a healthy starting
stack. Check for a running daily pipeline, backup or restore drill. Follow the
runbook on the host, including its manual steps between phases.

1. Run `sudo make -C /opt/aca/deploy/gx10 prepare-update`. Verify the rollback
   revision, off-site backup, checked-out commit and image pins before proceeding.
2. Apply required secret changes through the documented OpenBao procedure.
   Keep values out of chat, Git and command output.
3. Run `sudo make -C /opt/aca/deploy/gx10 apply-update`. Verify units and the
   runbook's application checks. Report the deployed revision and results.

On failure, stop at the failing step. Consult the runbook's recovery and rollback
sections and `docs/BACKUP_RESTORE.md` before any destructive recovery. Railway
was retired in November 2026. For development database branches use
`docs/SETUP.md` and the separate `neon-postgres` skill.
