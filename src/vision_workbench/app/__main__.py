"""`python -m vision_workbench.app`: serve the app, on this machine only unless told otherwise."""

import argparse
import os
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
        "--installed",
        action="store_true",
        help="no longer needed: the installed pipelines are always run",
    )
    parser.add_argument(
        "--pipelines",
        type=Path,
        metavar="FOLDER",
        help="also list every pipeline project in this folder, and offer it for new ones",
    )
    args = parser.parse_args(argv)
    if args.pipelines and not args.pipelines.is_dir():
        parser.error(f"{args.pipelines} is not a folder. Make it first; an empty one is fine")
    # A container has to listen on 0.0.0.0, so it says here that its port is published on the
    # computer's 127.0.0.1 only. The Compose file sets this; nothing else should.
    writable = os.environ.get("VW_WRITABLE") == "1"
    if args.pipelines and args.host != "127.0.0.1" and not writable:
        parser.error("--pipelines saves code, so it only works on 127.0.0.1")
    # On this machine the app runs the installed pipelines and may write: each gets its own image
    # folder, chosen in the app, and code and labels can be saved. Further off nothing is written,
    # and they all use --frames, or without it the images each one ships.
    choosing = args.host == "127.0.0.1" or writable
    if choosing and args.frames is not None and args.frames.is_file():
        parser.error("--frames needs a folder")
    secret = secrets.token_urlsafe(24) if choosing else ""
    chosen = Path.home() / ".vision-workbench" / "folders.json" if choosing else None
    # The folders the list of folders is kept to, and where releases are installed, in a container.
    roots = [Path(each) for each in os.environ.get("VW_FOLDERS", "").split(os.pathsep) if each]
    updates = os.environ.get("VW_UPDATES") if writable else None
    try:
        import uvicorn

        from vision_workbench.app.server import create_app
        from vision_workbench.images import ImageError, find_images

        if args.frames is not None:
            find_images(args.frames)  # say so now, not on the first page
        app = create_app(
            args.pipelines,
            secret,
            frames=args.frames,
            label=choosing,
            chosen=chosen,
            roots=roots,
            updates=Path(updates) if updates else None,
        )
    except ModuleNotFoundError as error:
        print(f"{error.name} is missing: install vision-workbench[app]", file=sys.stderr)
        return 2
    except ImageError as error:
        print(error, file=sys.stderr)
        return 2
    if writable and args.host != "127.0.0.1":
        print(
            "warning: saving is on and the app has no login. Publish its port on 127.0.0.1 only",
            file=sys.stderr,
        )
    elif args.host != "127.0.0.1":
        print(
            f"warning: the app has no login. Anyone who can reach {args.host} can use it, "
            "so only do this behind something that limits who can",
            file=sys.stderr,
        )
    address = f"http://127.0.0.1:{args.port}"
    print(f"Open {address}/pipelines", flush=True)  # uvicorn names 0.0.0.0, no address to open
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
