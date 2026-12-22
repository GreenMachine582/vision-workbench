# vision-workbench: notes for Claude sessions

Run the checks before each commit:

```sh
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Never open a PR that only changes `tasks.toml` or `TODO.md`. Put plan changes, and marking tasks done, in the next PR
that does real work, then run `rk tasks render`.
