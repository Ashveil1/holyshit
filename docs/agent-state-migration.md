# Agent state: the import from before B69

Before B69 the agent repl kept its state in the directory it was run from: up
to fourteen `agent-*.json` files (memory, wiki, patterns, attestations,
delegation, the learned log, the manifest, the registry, the tripwire, the
reviewers list and the four self-eval files). B69 moved state to a state
directory of its own, `HS_AGENT_STATE_DIR` if it is set and
`~/.local/state/holyshit/agent` otherwise.

The first repl run after the upgrade imports the old files once. When it moves
something it says so:

```
moved 14 state file(s) from /home/me/proj into /home/me/.local/state/holyshit/agent (one-time import from before B69; the old copies are gone)
```

When there is nothing to import it prints nothing. Running it again after a
successful import is a no-op, so there is nothing to undo and no flag to
remember.

## If the new directory is empty and your old files are still on disk

That is the import declining to run, not the import failing. The old repl
wrote `agent-manifest.json` when a manifest was accepted, and that file is the
discriminator: a directory holding `agent-*.json` files but no readable
`agent-manifest.json` is what a checkout looks like after another suite ran in
it, and importing that moved files out of a CI checkout and broke ten agent
suites. So the import does nothing there, by design. An empty state directory
that is honest about being empty is worth more than half a merged store.

The manifest is evidence about the directory, not a list of what to take. It
only ever covered pattern files, so importing what it lists would drop
`agent-memory.json` and the rest. The import takes everything the old repl
could have written.

## What it will not overwrite

A destination file that already holds different state that parses wins
outright: the import stops and touches nothing at all. A destination file that
does not parse is the tail of our own interrupted write, and is rewritten.

## What it deletes, and what it leaves behind

Only the sources whose copies this run created. Copy-then-delete loses the
last good copy when a run is killed between the two, so the whole set is
written and read back equal before anything is deleted, and a file already at
the destination with the same content counts as done.

Two consequences worth knowing:

* If the state directory is the directory the repl runs in, every destination
  already exists, nothing is created, nothing is deleted, and the import is a
  no-op. Every agent suite drives the repl that way, and a user can point
  `HS_AGENT_STATE_DIR` at their checkout.
* A run that copied and then died before deleting leaves its sources in place.
  A later run finds the copies equal and leaves them too. They are inert, and
  the state is imported.

The deletion is `rm -f -- '<name>'` with the name taken from the fixed list of
fourteen, never from the environment: the destination comes from
`HS_AGENT_STATE_DIR`, which any program or user can set, so it never goes into
a shell string.

State writes leave a temporary file behind, so `.gitignore` covers
`agent-*.json.tmp` as well as the state files themselves.
