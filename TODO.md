<!-- >>> repo-kit: tasks -->
## Phase 1: Standalone use

Done when someone with only this repo can run a pipeline on a folder of images, and look at the results, without writing Python.

- [ ] **(lead)** `vision list` shows the installed pipelines
- [ ] **(lead)** `vision run` writes results for an image or a folder
- [ ] **(lead)** Draw a result over its image
- [ ] **(lead)** Publish the container image to GHCR on release
- [ ] **(lead)** Bring the README up to the repo-kit style
- [ ] **(you)** Release Phase 1 and make the GHCR package public

## Phase 2: A second kind of pipeline

Done when a pipeline for a second, unrelated game reads its saved frames through `vision run`, and every contract change it forced is recorded.

- [ ] **(you)** Pick the second game and supply saved frames
- [ ] **(lead)** Build the second game's pipeline as its own wheel
- [ ] **(lead)** Record every contract change the second pipeline forces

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

## Phase 6: Train Valley World

Done when the solver reads its board through Vision Workbench with the same results as before, and contract major 1 is released.

- [ ] **(lead)** Adapter in the Train Valley World solver
- [ ] **(lead)** Prove the adapter matches tvw-detect
- [ ] **(lead)** Decide whether a session needs finish()
- [ ] **(lead)** Freeze contract major 1

## Later

Ideas that wait for a real need.

- **(lead)** Generic labelling tool
- **(lead)** Learned models
- **(lead)** Run pipelines in their own environments
- **(lead)** Build pipelines from a node graph
<!-- <<< repo-kit: tasks -->
