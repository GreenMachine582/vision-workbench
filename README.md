# vision-workbench

Run computer vision pipelines that are installed as ordinary Python wheels. A pipeline declares a
`vision.pipelines` entry point. vision-workbench finds it, runs it on frames and checks what it
returns against a small contract. The contract is at major 0 and may change in any release.

Check an installed pipeline:

```sh
uv run vision validate flat-boxes
```

`examples/flat-boxes` is a small example pipeline.

## Docs

- [Architecture](docs/architecture.md)
- [Decisions](docs/decisions.md)

## Develop

```sh
uv sync
uv run pytest
```
