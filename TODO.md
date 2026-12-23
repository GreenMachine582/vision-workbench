<!-- >>> repo-kit: tasks -->
## Phase 1: Standalone use

Done when someone with only this repo can run a pipeline on a folder of images, and look at the results, without writing Python.

- [ ] **(you)** Release Phase 1 and make the GHCR package public

## Phase 4: App

The app has no login, so it listens on 127.0.0.1 by default. In a container it has to listen on 0.0.0.0, and the docs
publish its port on the host's 127.0.0.1 only.

Done when a pipeline can be tuned in the browser: change its config or code, see the frame again, and compare the evaluation, with a crash or hang in the pipeline leaving the app running.

- [ ] **(lead)** Refine the app's UI from Matt's feedback (blocked: waits for Matt's feedback)
- [ ] **(lead)** Make writing a pipeline simpler (blocked: waits for a brainstorm with Matt)
- [ ] **(lead)** Connect the app to Google Drive
- [ ] **(lead)** Fetch pipeline code and images from Google Drive
- [ ] **(lead)** Save pipeline code and images to Google Drive

## Phase 5: Export

Done when one command turns a pipeline that passed its checks into a wheel that says what it is and how well it did, and refuses one that didn't.

- [ ] **(lead)** Commit a pipeline's code from the app
- [ ] **(lead)** Set export's pass marks in the app
- [ ] **(lead)** Record expected results in the app
- [ ] **(lead)** Fetch model files by URL and checksum

## Phase 6: First real consumer

Done when an application gets the same results through Vision Workbench as from the detector it had before, and contract major 1 is released.

- [ ] **(lead)** Adapter in a consumer's own repo
- [ ] **(lead)** Prove the adapter matches the consumer's existing detector
- [ ] **(lead)** Freeze contract major 1

## Phase 7: Self-hosting

The app on another device, such as a home server. After v1, which is local first, and only once Matt says to start.
Requirement: avoid hosting the user's data. Open question: how to reach it. One option is that a browser reads a folder
the user picks without uploading it to storage, though support differs between browsers.

Done when someone signs in to the app on another device and runs their own pipelines on their own images, without the server keeping either.

- [ ] **(lead)** Users and sign-in (blocked: after v1, and waits for Matt's go-ahead)
- [ ] **(lead)** A database for the app's own records (blocked: after v1, and waits for Matt's go-ahead)
- [ ] **(lead)** Reach images and code that stay on the user's device (blocked: after v1, and waits for Matt's go-ahead)
- [ ] **(lead)** Run pipeline code safely on a shared server (blocked: after v1, and waits for Matt's go-ahead)
- [ ] **(lead)** Deploy on a home server (blocked: after v1, and waits for Matt's go-ahead)

## Later

Ideas that wait for a real need.

- **(lead)** Generic labelling tool
- **(lead)** Learned models
- **(lead)** Run pipelines in their own environments
- **(lead)** Build pipelines from a node graph
<!-- <<< repo-kit: tasks -->
