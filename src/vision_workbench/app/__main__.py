"""`python -m vision_workbench.app`: serve the app, on this machine only unless told otherwise."""

import argparse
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
        help="a folder of images to run the installed pipelines on; without it, made-up data",
    )
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--host", default="127.0.0.1", help="the address to listen on")
    args = parser.parse_args(argv)
    try:
        import uvicorn

        from vision_workbench.app.server import create_app
        from vision_workbench.images import ImageError, find_images

        if args.frames is not None:
            find_images(args.frames)  # say so now, not on the first page
        app = create_app(args.frames)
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
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
