"""`python -m vision_workbench.app`: serve the app on this machine only."""

import argparse
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m vision_workbench.app", description="Serve the app on 127.0.0.1."
    )
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument(
        "--pipelines",
        type=Path,
        metavar="FOLDER",
        help="a folder of pipeline projects whose source may be edited and saved",
    )
    args = parser.parse_args(argv)
    if args.pipelines and not args.pipelines.is_dir():
        parser.error(f"{args.pipelines} is not a folder")
    secret = secrets.token_urlsafe(24) if args.pipelines else ""
    try:
        import uvicorn

        from vision_workbench.app.server import create_app
    except ModuleNotFoundError as error:
        print(f"{error.name} is missing: install vision-workbench[app]", file=sys.stderr)
        return 2
    if secret:
        # After the #, the key stays in the browser: it is never part of a request's address.
        print(f"Edit code at http://127.0.0.1:{args.port}/code#key={secret}", flush=True)
    uvicorn.run(create_app(args.pipelines, secret), host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
