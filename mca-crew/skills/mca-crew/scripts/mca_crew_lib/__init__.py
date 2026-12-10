"""mca-crew relay internals. `scripts/relay.py` is the only entry point.

Module map (each imports only the ones above it in its own column of concerns):

  constants   schemas, required mca features, the default request, ids and patterns
  errors      Fail / Interrupted
  util        timestamps, JSON output, state folder, nesting depth
  policy      the permission boundary: tools per mode, bash allow/deny rules, variables never passed on
  report      the structured report schema and its validator
  hosts       which calling agent runs the relay
  prompts     the worker's appended system text
  discovery   `mca info --json`: features, providers, models, efforts, keys
  labels      the run's name, and the title and labels its mca session gets
  command     run record -> `mca run` argv and the worker's environment
  gitops      git status, read-only fingerprint, implement worktrees
  processes   process identity and process-group stops
  records     run records on disk and the state lock
  evidence    the report's checks and citations vs mca's activity ledger
  results     mca's `result` object -> record; git observation
  execution   the gated launch of mca and recovery of lost workers
  followup    a fresh session in an earlier run's worktree; a fork's model; the large-fork check
  request     request inheritance and validation against `mca info`
  digest      the short view commands print (the full record stays in run.json)
  preflight   `preflight`, `models`
  run         `run`
  messages    `messages`: prompts and final responses of an mca session, by number
  commands    `status`, `list`, `verify`, `cancel`, background worker
  cli         argument parsing and main()

When mca gains a run flag: add the relay option in cli.py, its default in constants.DEFAULT_REQUEST,
validation in request.py, and the translation in command.mca_args.
"""
