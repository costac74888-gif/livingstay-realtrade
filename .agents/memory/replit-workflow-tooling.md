---
name: Replit workflow tooling quirks
description: Non-obvious workflow lifecycle and isolated mockup-preview routing behaviors.
---

- `configureWorkflow` can append the edited workflow to `Project`'s Run sequence
  even with `autoStart:false`; this is separate from whether it starts immediately.
  **Why:** changing a batch command unexpectedly made preview startup include
  production collection, despite the project's preview-only Run boundary.
  **How to apply:** inspect the resulting Project tasks after workflow edits,
  restore the preview-only sequence through validated configuration replacement,
  and keep a regression check for that boundary. Preserve unrelated schedules.

- `configureWorkflow({autoStart:false})` on an already-running workflow does NOT stop the
  running process. It only reconfigures the definition; the current run keeps going.
  **How to apply:** to actually STOP a running workflow, call `removeWorkflow` (it stops +
  removes). To keep the definition but stop it AND prevent auto-start on container wake:
  `removeWorkflow` then `configureWorkflow({autoStart:false})` to recreate it dormant
  (it lands in `finished`/`not_started`, won't auto-start).

- Workspace repls SLEEP when the user is away. All workflows auto-restart together when the
  container wakes (their log timestamps share the wake time). A "background" workflow does NOT
  run continuously overnight in the workspace — for true unattended runs use a Scheduled/Reserved
  Deployment.
  **Why:** matters for any long-running backfill/sync framed as "runs overnight". In the
  workspace it only runs while the repl is awake, and multiple auto-start workflows will contend
  for the same external API on wake.

- Adding a workspace secret can restart all configured workflows, not just the one
  consuming it. **How to apply:** inspect the affected workflow states after a
  secret addition before assuming unrelated services stayed untouched.

- Do not change an existing Autoscale web artifact to the Scheduled deployment target just to add
  cron work. Run the scheduled job as a separate artifact/deployment; a legacy single-artifact
  project may need migration first.
  **Why:** a deployment target belongs to one artifact, so replacing Autoscale with Scheduled
  stops serving the website.
  **How to apply:** prepare and verify the batch code first, promote its production schema, then
  create a separate scheduled artifact after informed migration approval.

- ORPHAN PROCESSES accumulate across restarts and are the first thing to suspect when
  (a) code edits don't take effect / routes randomly 404, or (b) every DB query & HTTP request
  times out (rc=124). Two flavors seen: `gunicorn --reuse-port` leaves old MASTERS bound to
  :5000 (kernel load-balances between old+new → stale code served intermittently as 404s); and
  a sync/backfill workflow can leave DUPLICATE `sync_batch.py` processes running concurrently
  (2x DB write load → total write contention, reads still OK).
  **How to apply:** `ps -eo pid,etime,cmd | grep -E "[g]unicorn|[s]ync_batch"`, `kill -9` the
  extra/older PIDs, then run verification in that clean window. For DB-heavy verification, kill
  the sync workers FIRST (they're idempotent/resumable), test, then `restart_workflow` them.
  Prefer Flask `test_client` in a SEPARATE process (needs `PYTHONPATH=/home/runner/workspace`)
  to sidestep the single busy gunicorn worker entirely.

- For the separate mockup-sandbox artifact, a screenshot request to localhost:5000
  with its `/__mockup/preview/...` path may return Flask's 404 even while the
  artifact workflow is healthy. The external workspace domain routes that path
  to the artifact; for local visual verification, use the artifact workflow's
  own open port with the same path.
  **Why:** port 5000 belongs to the main Flask app and does not replicate the
  external artifact path router in local screenshot calls.
  **How to apply:** read the artifact workflow's actual open port; use it in
  `Screenshot`'s `appPreview.port`, and keep the standard external-domain path
  for the canvas iframe.
