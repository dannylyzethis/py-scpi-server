# SCPI Emulator Development Roadmap

Beads (`bd`) is the source of truth for issue status, priority, ownership, and dependencies. This
file explains where to look; it deliberately does not duplicate open/closed checkboxes that become
stale.

## Current initiative

The modular layout, consolidated CI, raw/VXI-11/HiSLIP transports, and asynchronous SRQ delivery are
already in the tree. Instrument behavior lives in `instrument.py`, configuration loading in
`configuration.py`, process lifecycle in `cli.py` and `runtime.py`, and command behavior in the
`scpi` package. The transitional `emulator.py` facade is gone. CSV compatibility preserves parameter
case and quote-safe program-message boundaries. CI's `push` trigger is limited to `main` and version
tags, while `pull_request` covers review runs.

Beads remains the live backlog for work that is still open. Use these commands for that view:

```powershell
bd show scpi-67f
bd ready
bd blocked
bd graph scpi-67f
```

## Product destination

The project lets users discover available emulator drivers, assemble reusable virtual ATE benches,
and develop automation before physical equipment, rack space, or laboratory access is available.
The practical target is to complete roughly 80–90% of ordinary driver and test-sequence development
before final validation against real hardware.

Deterministic scenarios supply queued DUT-facing scalar readings, complex traces, tables, events,
and errors. Instrument drivers map those streams into their own SCPI, triggering, status, and data
semantics. Digital DUT behavior and development-board protocols remain a separate companion-project
concern.

## Working agreement

```powershell
bd ready
bd show <issue>
bd update <issue> --claim
# implement and verify the issue
bd close <issue> --reason "Implemented and verified ..."
```

Do not close an issue until its acceptance criteria and relevant tests, coverage, license, manifest,
package, and transport gates pass.
