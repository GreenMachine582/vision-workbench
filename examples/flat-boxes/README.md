# flat-boxes

An example pipeline for vision-workbench. It finds flat-coloured boxes on a plain background.
It uses only numpy and vision-workbench.

- Pure red, green and blue boxes get that label. Boxes of any other colour are reported with no
  label.
- The first frame it can read sets the background colour, and later frames reuse it.
- It refuses frames with no uniform border (`no_background`) or too many colours (`not_flat`).

Check it with:

```sh
uv run vision validate flat-boxes
```

It is all in `src/flat_boxes/pipeline.py`: a `LABELS` list and a `run` function, which uses `memory` for the
background and has one setting.
