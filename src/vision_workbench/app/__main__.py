"""`python -m vision_workbench.app`: serve the app, on this machine only unless told otherwise."""

import argparse
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m vision_workbench.app", description="Serve the Vision Workbench app."
    )
    parser.add_argument(
        "--frames",
        type=Path,
        help="a folder of images to offer each pipeline; the app asks which folder each one uses",
    )
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--host", default="127.0.0.1", help="the address to listen on")
    parser.add_argument(
        "--pipelines",
        type=Path,
        metavar="FOLDER",
        help="a folder of pipeline projects whose source may be edited and saved",
    )
    parser.add_argument(
        "--label",
        action="store_true",
        help="save labels in a pipeline's image folder, made by correcting what it saw",
    )
    args = parser.parse_args(argv)
    if args.label and args.host != "127.0.0.1":
        parser.error("--label saves files, so it only works on 127.0.0.1")
    if args.pipelines and not args.pipelines.is_dir():
        parser.error(f"{args.pipelines} is not a folder. Make it first; an empty one is fine")
    if args.pipelines and args.host != "127.0.0.1":
        parser.error("--pipelines saves code, so it only works on 127.0.0.1")
    # Real pipelines rather than made-up data. On this machine each gets its own image folder,
    # chosen in the app; further off none can be chosen, so they all use --frames.
    real = args.frames is not None or args.pipelines or args.label
    choosing = bool(real) and args.host == "127.0.0.1"
    if choosing and args.frames is not None and args.frames.is_file():
        parser.error("--frames needs a folder")
    secret = secrets.token_urlsafe(24) if choosing else ""
    chosen = Path.home() / ".vision-workbench" / "folders.json" if choosing else None
    try:
        import uvicorn

        from vision_workbench.app.server import create_app
        from vision_workbench.images import ImageError, find_images

        if args.frames is not None:
            find_images(args.frames)  # say so now, not on the first page
        app = create_app(
            args.pipelines, secret, frames=args.frames, label=args.label, chosen=chosen
        )
    except ModuleNotFoundError as error:
        print(f"{error.name} is missing: install vision-workbench[app]", file=sys.stderr)
        return 2
    except ImageError as error:
        print(error, file=sys.stderr)
        return 2
    if args.host != "127.0.0.1":
        print(
            f"warning: the app has no login. Anyone who can reach {args.host} can use it, "
            "so only do this behind something that limits who can",
            file=sys.stderr,
        )
    # After the #, the key stays in the browser: it is never part of a request's address.
    address = f"http://127.0.0.1:{args.port}"
    if args.pipelines:
        print(f"Edit code at {address}/code#key={secret}", flush=True)
    if args.label:
        print(f"Label frames at {address}/pipelines#key={secret}", flush=True)
    elif choosing:
        print(f"Choose image folders at {address}/pipelines#key={secret}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
