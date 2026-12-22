# vision-workbench

Run computer vision pipelines that are installed as ordinary Python wheels. A pipeline declares a
`vision.pipelines` entry point. vision-workbench finds it, runs it on frames and checks what it
returns against a small contract. The contract is at major 0 and may change in any release.

To try it on its own, from an empty folder to a result, follow the
[standalone guide](docs/standalone.md). It covers installing, writing a pipeline, running it
on images, and Docker.

In a clone, this checks the example pipeline, `examples/flat-boxes`:

```sh
uv run vision validate flat-boxes
```

## Docs

- [Standalone guide](docs/standalone.md)
- [Architecture](docs/architecture.md)
- [Decisions](docs/decisions.md)
- [Roadmap](docs/roadmap.md)

## Develop

```sh
uv sync
uv run pytest
```

## Licence

[MIT](LICENSE)
