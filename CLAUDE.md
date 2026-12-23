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

## UI principles

- Use greentechhub-ui's components first. Build one here only when it has none.
- Keep the top of a page short: the page's name is in the top bar, and one row holds back, breadcrumbs and actions.
- Say a thing once. A heading, card title or label doesn't repeat the one above it.
- Pair actions with an icon, and use each icon for one meaning. An icon alone needs a `title` and an `aria-label`, and
  decorative icons take `aria-hidden="true"`.
- Put long explanations behind an info icon with a `title` and `aria-label`, or a `<details>`.
- Lay out short fields side by side where there is room.
- Say which fields are required or optional. Show an error beside its field, and keep what was typed.
- Offer two ways of doing one thing as tabs or a toggle, not as two forms on one page.
- Check new screens on a narrow and a wide window, in light and dark, with the keyboard.
