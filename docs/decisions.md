[← Back to README](../README.md)

# ⚖️ Decisions

## Sessions, not stateless frames

A pipeline is opened as a session and sent frames one at a time. Sessions can hold perception
state, such as a camera's calibration or the background colour, so later frames don't repeat that
work. They never hold application state. What observations mean over time is the caller's job.

Rejected: a stateless `process(frame)` function. It would force every pipeline to recalibrate on
every frame or hide state in globals.

## A worker process for each pipeline

The app runs each pipeline in a process of its own, started with that pipeline project's interpreter. Code being
tuned will crash and hang, and two projects may need dependencies that conflict. Reload means replacing the process.
Frames and results cross a pipe: a JSON header, then the raw pixels.

It protects the host from crashes and hangs. It is not a sandbox: the pipeline has all of the user's permissions.

Rejected:

- `importlib.reload`. It leaves old objects and extension modules in place.
- `multiprocessing`. It runs the host's own environment, and passes pickles.
- A local socket. It would be one more thing that other programs on the machine could reach.

The cost: a reload imports everything again, and a session's state is lost. The worker writes no `.pyc` files,
because an edit that keeps a file's size within the same second would leave a stale one in use.

## Wheels, not custom bundles

A pipeline is a normal Python wheel that declares an entry point. Installing, versioning and
removing it use the usual tools, and its dependencies are resolved by pip or uv.

Rejected: a custom bundle format with its own loader. It would need its own packaging, isolation
and dependency handling, and gain little.

The cost: pipelines installed together share one environment, so their dependencies must be
compatible. Module names only clash if two wheels ship the same top-level package.

## One package, with an optional app extra later

There is one package, `vision-workbench`. A user interface, if built, will be an optional extra
(`vision-workbench[app]`) in the same package. It is not built yet. Pipelines depend only on the
light base install.

Rejected: separate packages for contracts, runtime and app. They would need separate versions and
releases for no benefit at this size.

## Pipelines don't pass results to each other

A consumer may run several pipelines on one frame, one for each kind of thing it looks for. Each gets
the frame and nothing else, and the consumer puts the results together. `examples/tictactoe` tries
this with one pipeline for the board and one for the pieces.

What it showed:

- The contract needed no change. Outlines are in image pixels, which every pipeline shares, and the
  board's `Space` turns them into cells. Putting the two together is a few lines in the consumer.
- One pipeline can refuse a frame that another reads: the pieces are found with or without a board.
  The consumer decides what that means.
- Shared work is repeated. Both pipelines separate the image from its background, which is about a
  fifth of the time each takes. That is cheap here. An expensive step, such as calibrating a board
  seen at an angle, would be repeated by every pipeline that needs it.
- The contract doesn't say what a space's units are. The board's are cells, and only its README says
  so.
- An observation with nothing to name still needs a label, because having none means abstaining. So
  the board's cells carry the label `cell`, the same as their kind.

Rejected for now: letting one pipeline take another's result. It would add an order to run them in,
and a refusal in one would spread to the others. Pipelines in the same wheel can already share code,
and two that always need the same expensive step can be one pipeline. A real consumer would justify
it by showing one of these, where neither of those is enough:

- timings where the repeated step makes it too slow for its use;
- wrong answers because two pipelines worked out the same thing differently.

Generated images can't show either.

## The app is built on greentechhub-ui

The app is server-rendered: FastAPI, Jinja and htmx, with the components of
[greentechhub-ui](https://github.com/GreenMachine582/greentechhub-ui) and a little plain JavaScript. There is no build
step, and the pages ask for nothing from another host. greentechhub-ui comes from a git tag, in the `app` extra only, so
the base install doesn't change.

It lacks some of what the app needs, such as a frame with outlines on it. Those components live in this repo, named
`vw_*`, apart from the pages and from anything about one pipeline, so that they can move to a shared package later.

Rejected:

- Porting the JavaScript of an existing studio tool. Much of it is about one consumer's subject, and it would be a
  second set of controls and themes to keep.
- React, or another framework that needs a build step.

## The app manages many pipelines, and edits their code

Each pipeline has its own frames, config, stages, evaluation and code. One screen with one config would only work with
one pipeline active at a time.

The app has a plain code editor for defining and updating a pipeline. The first design left editing to your own editor,
and this replaces that.

Saved code goes straight to files in a folder of pipeline projects that the app is pointed at. Your own editor sees the
same code, and git keeps the history. [app.md](app.md#editing-code) says what must hold for a save to be written.

Rejected: a site for a single pipeline, keeping edited code anywhere but the project's own files, and a richer editor such as Monaco or CodeMirror, which would need a build step
or a large copy of someone else's files.

### Code edited in the app may only use what is listed

`vision_workbench.allowlist` names the imports, library functions, attributes, built-ins and syntax that pipeline code
may use, and refuses the rest. NumPy and OpenCV are listed function by function, with nothing that reads or writes a
file. It reads the source without running it, so the app can call it on Save and the worker again when it loads a
pipeline. It catches mistakes and obvious misuse; it is not a sandbox, and container isolation is left for later.

When loading, the worker refuses the files that are imported, not every file in the package. A wheel may also hold
code that the pipeline never runs, such as the tic-tac-toe image generator.

Rejected: allowing a library and banning only its file functions, because a new release would be allowed by default.

## A pipeline can be written as functions

Someone writing a first pipeline had to start from two classes and the contract before any detection. So a file may
hold just `LABELS` and `run`, and `vision_workbench.authoring` makes the pipeline from them when it is loaded. The
contract hasn't changed, and a consumer that uses `load_pipeline` can't tell the difference.

- `run` may keep things between images in `memory`, which belongs to the session.
- `LABELS` must be written out. Finding labels by reading the code instead would accept a misspelt one as new,
  and two of the three examples pick theirs while running.
- Stages are found by reading the calls of `show`. A wrong one only costs a picture, so they need no list.
- It is found by the entry point's name being missing, so no file or setting says which way a pipeline is written.

Rejected: a decorator, and a line at the end of the file that makes the pipeline. Both are things to copy without
knowing why. Also building pipelines by drag and drop, and a base class, which still starts with a class.

## Stages are optional, and shown by the pipeline's code

A pipeline may name the images it works from, in `stages`, and give its sessions a `process_stages(frame, show)`
that does what `process` does and calls `show(name, image)` along the way. A host calls it only when it wants the
images, so otherwise they cost nothing. An image that would take work to draw goes behind `if show:`, as the
tic-tac-toe pipelines do. It adds to contract 0 without changing it: a pipeline without stages is run as before.

The images are masks, grey or RGB, of any size, and the host turns them into RGB. Stages are part of the code, so
they can't be added or rearranged in the app.

Rejected:

- An extra argument to `process`. Every pipeline would need it, or the host would have to guess from the signature.
- Returning the images in the `Result`. It is the answer to a frame, and is saved and compared as JSON.
- A second call for the images after `process`. A session keeps state, so the second run could differ.

## A session may revise earlier results at the end

A detector may retry a frame it couldn't read once later frames have told it more. `process` returns each result at
once, so an early result could never change. A first real detector was compared on 60 saved frames: moved behind the
contract it matched its old self on all but the frames its retry pass touches. It read 3 frames less, and refused 3
more in different words. With a `finish()` added to its session, all 60 matched.

So a session may add `finish()`, returning a new result for each frame it now reads differently. It is optional, found
on the session, and adds to contract 0 without changing it. [Architecture](architecture.md#revising-earlier-results)
has the rules.

Rejected:

- Holding results back in `process` until the pipeline is sure. A live caller needs an answer for each frame.
- Returning revisions from `process` as later frames arrive. Every caller would have to handle a changing past on
  every frame, and the detector only retries at the end.
- Calling `finish` again and again during a live run. A session would need to stay correct after it, which is more to
  ask of every pipeline than one call at the end.

## Notes

- Contract major 0 may change in any release. A pipeline is loaded only when its `contract` equals
  the runtime's major.
- Observation keys and space names are unique within a result, so callers can use them as lookup
  keys.
