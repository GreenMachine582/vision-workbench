"""`python -m vision_workbench.app`: serve the app on this machine only."""

import argparse
import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m vision_workbench.app", description="Serve the app on 127.0.0.1."
    )
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args(argv)
    try:
        import uvicorn

        from vision_workbench.app.server import create_app
    except ModuleNotFoundError as error:
        print(f"{error.name} is missing: install vision-workbench[app]", file=sys.stderr)
        return 2
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
