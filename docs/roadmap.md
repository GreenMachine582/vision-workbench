[← Back to README](../README.md)

# 🗺️ Roadmap

This page says why the phases come in this order, and how to tell that each one is finished. The
tasks themselves are in [TODO.md](../TODO.md), which is generated from `tasks.toml`.

The order follows one idea: the contract is the part that is expensive to change. So it is tried on
generated images first, the tools are built on something already in use, and the contract is frozen
only after a real application has used it.

An application that uses pipelines is called a consumer here. One consumer may use several
pipelines, one for each kind of thing it looks for. They needn't know about each other: the consumer
puts their results together.

## Phase 1: Standalone use

Running a pipeline on saved images, and looking at what it saw, comes first because every later
phase needs it: evaluation, export and the app all start by running a pipeline on saved frames.

**Exit test:** someone with only this repo runs a pipeline on a folder of images, and looks at the
results drawn on them, without writing Python. It works from a published container as well.

## Phase 2: Generated tic-tac-toe

`flat-boxes` was written alongside the contract, so it can't show much about what the contract gets
wrong. A generated tic-tac-toe board asks more of it: one pipeline finds the board and its cells,
another finds the pieces, and a caller combines the two. The exact truth is known for every image, so
the whole test suite can use it.

Generated images prove the contract and the tools. They say nothing about how accurate a pipeline is
on real images, which is why the contract isn't frozen here.

**Exit test:** a caller rebuilds the whole position from two pipelines that know nothing of each
other. What running several pipelines on one frame needs from the contract is written down.

## Phase 3: Evaluation

Validation shows that a pipeline keeps to the contract, not that it is right. Two rules matter most
here:

- **Split by session, never by frame.** Frames from one session look nearly the same, so splitting
  them would test a pipeline on what it was tuned on.
- **Refusing and abstaining aren't mistakes.** Counting them as such would reward guessing. They
  are reported on their own, so a pipeline can't hide behind them either.

**Exit test:** one command says how good a pipeline is on sessions it wasn't tuned on. Another fails
when a change alters the results on saved frames.

## Phase 4: App

The app makes tuning faster. It comes after the commands so that running and scoring a pipeline stay
a view on top of them, and before export because a pipeline is tuned on real images before it is worth
packaging. The app is also where real images are labelled, by correcting a pipeline's results.
Pipelines run in a separate process, because code being tuned will crash and hang.

The app has no login. It listens on 127.0.0.1 by default. A container has to listen on 0.0.0.0 to be
reached at all, so there the host's side of the port is published on 127.0.0.1 only.

**Exit test:** a pipeline can be tuned in the browser from frame to evaluation, and a crash or a
hang in it leaves the app running.

## Phase 5: Export

A wheel can already be built by hand. Export adds the proof: which commit it came from, which models
it uses and how it scored. It needs Phase 3, because there is nothing to prove without it.

**Exit test:** one command builds a wheel from a pipeline that passes, and refuses one that doesn't.
The wheel's facts can be read without running its code.

## Phase 6: First real consumer

An application that already has a working detector moves it behind the contract. Doing this early
would gain that application little, and would bend the contract towards it. By this phase there are
tools to show that nothing got worse. The adapter lives in the consumer's own repo, and nothing about
what it looks at comes into this one.

A detector may retry a frame once later ones have been read, so an early result can change. The
evidence showed that a session needs a `finish()` step for that, and it has one
([decisions](decisions.md#a-session-may-revise-earlier-results-at-the-end)).

**Exit test:** the consumer gets the same results through Vision Workbench as from the detector it
had before. The contract has then been used for real, and major 1 is frozen.

## Phase 7: Self-hosting

Version 1 is local first: the app, the images and the code are on one computer. This phase puts the app on another
device, such as a home server, and waits until v1 is out and the owner says to start. It needs sign-in, a database for
the app's own records, and a way to run pipeline code that other users can't be harmed by, since the worker isn't a
sandbox.

Sign-in will use authentik for single sign-on, which can also help manage each user's Google Drive access.

**Requirement:** avoid hosting the user's data. Images and pipeline code stay on their device.

**Open question:** how the server reaches them. One option is that a browser reads a folder the user picks without
uploading it to storage, though support for this differs between browsers.

**Exit test:** someone signs in from their own device and runs their own pipelines on their own images, and the server
keeps neither.

## Later

A generic labelling tool, learned models, separate environments for pipelines and a node graph are
parked. Each waits until a real pipeline needs it.
