<!-- >>> repo-kit: tasks -->
## Phase 1: Standalone use

Done when someone with only this repo can run a pipeline on a folder of images, and look at the results, without writing Python.

- [ ] **(lead)** Publish the container image to GHCR on release
- [ ] **(you)** Release Phase 1 and make the GHCR package public

## Phase 2: Generated tic-tac-toe

Done when a caller can rebuild a whole generated position from two pipelines that know nothing of each other, and what that needs from the contract is recorded.

- [ ] **(lead)** Generate tic-tac-toe images with exact ground truth
- [ ] **(lead)** Pipeline for the tic-tac-toe board and its cells
- [ ] **(lead)** Pipeline for the tic-tac-toe pieces
- [ ] **(lead)** Use both tic-tac-toe pipelines in the test suite
- [ ] **(lead)** Record what several pipelines on one frame need from the contract

## Phase 3: Evaluation

Done when one command says how good a pipeline is on frames from sessions it wasn't tuned on, and another fails when a change makes it worse.

- [ ] **(lead)** Dataset index for saved frames and their labels
- [ ] **(lead)** `vision test` compares saved frames with expected results
- [ ] **(lead)** Score results by key and by box overlap
- [ ] **(lead)** `vision evaluate` writes an accuracy report

## Phase 4: Export

Done when one command turns a pipeline that passed its checks into a wheel that says what it is and how well it did, and refuses one that didn't.

- [ ] **(lead)** `vision export` builds a wheel only after its checks pass
- [ ] **(lead)** Generate vision.json inside the wheel
- [ ] **(lead)** Fetch model files by URL and checksum

## Phase 5: App

The app has no login, so it listens on 127.0.0.1 by default. In a container it has to listen on 0.0.0.0, and the docs
publish its port on the host's 127.0.0.1 only.

Done when a pipeline can be tuned in the browser: change its config or code, see the frame again, and compare the evaluation, with a crash or hang in the pipeline leaving the app running.

- [ ] **(lead)** Run pipelines in a worker process with reload and timeout
- [ ] **(lead)** App extra with a frame viewer
- [ ] **(lead)** Config form generated from config_model
- [ ] **(lead)** Inspect the stages inside a pipeline
- [ ] **(lead)** Evaluation view
- [ ] **(lead)** Run the app in a container

## Phase 6: First real consumer

Done when an application gets the same results through Vision Workbench as from the detector it had before, and contract major 1 is released.

- [ ] **(lead)** Adapter in a consumer's own repo
- [ ] **(lead)** Prove the adapter matches the consumer's existing detector
- [ ] **(lead)** Decide whether a session needs finish()
- [ ] **(lead)** Freeze contract major 1

## Later

Ideas that wait for a real need.

- **(lead)** Generic labelling tool
- **(lead)** Learned models
- **(lead)** Run pipelines in their own environments
- **(lead)** Build pipelines from a node graph
<!-- <<< repo-kit: tasks -->
