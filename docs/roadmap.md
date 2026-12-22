# Roadmap

This page says why the phases come in this order, and how to tell that each one is finished. The
tasks themselves are in [TODO.md](../TODO.md), which is generated from `tasks.toml`.

The order follows one idea: the contract is the part that is expensive to change, so it should meet
two unrelated games before it is frozen, and tools should be built on something already in use.

## Phase 1: Standalone use

The runtime can load and check a pipeline, but using one on images still takes a script. Closing
that gap comes first because every later phase needs it: evaluation, export and the app all start
by running a pipeline on saved frames.

**Exit test:** someone with only this repo runs a pipeline on a folder of images, and looks at the
results drawn on them, without writing Python. It works from a published container as well.

## Phase 2: A second kind of pipeline

`flat-boxes` was written alongside the contract, so it can't show what the contract gets wrong. A
real game can. This comes before evaluation because a change to the contract would change the
stored labels and expected results too.

**Exit test:** a pipeline for a second game, in its own wheel, reads that game's saved frames
through the same command. Every contract change it needed is written down, with the reason.

## Phase 3: Evaluation

Validation shows that a pipeline keeps to the contract, not that it is right. Two rules matter most
here:

- **Split by session, never by frame.** Frames from one session look nearly the same, so splitting
  them would test a pipeline on what it was tuned on.
- **Refusing and abstaining aren't mistakes.** Counting them as such would reward guessing. They
  are reported on their own, so a pipeline can't hide behind them either.

**Exit test:** one command says how good a pipeline is on sessions it wasn't tuned on. Another fails
when a change alters the results on saved frames.

## Phase 4: Export

A wheel can already be built by hand. Export adds the proof: which commit it came from, which models
it uses and how it scored. It needs Phase 3, because there is nothing to prove without it.

**Exit test:** one command builds a wheel from a pipeline that passes, and refuses one that doesn't.
The wheel's facts can be read without running its code.

## Phase 5: App

The app makes tuning faster, but it does nothing the commands can't do. It comes after them so that
it stays a view on top of them. Pipelines run in a separate process, because code being tuned will
crash and hang.

The app has no login. It listens on 127.0.0.1 by default. A container has to listen on 0.0.0.0 to be
reached at all, so there the host's side of the port is published on 127.0.0.1 only.

**Exit test:** a pipeline can be tuned in the browser from frame to evaluation, and a crash or a
hang in it leaves the app running.

## Phase 6: Train Valley World

The solver already has a working detector, so moving it early would gain little and would bend the
contract towards one game. By this phase there are tools to show that nothing got worse. The adapter
lives in the solver's repo, and nothing about the game comes into this one.

One question is left open until then: the solver retries frames once later ones have been read, so
an early result can change. Whether a session needs a `finish()` step for that is decided on the
evidence.

**Exit test:** the solver gets the same results through Vision Workbench as from its own command.
Two unrelated games then use the contract, and major 1 is frozen.

## Later

A generic labelling tool, learned models, separate environments for pipelines and a node graph are
parked. Each waits until a real pipeline needs it.
