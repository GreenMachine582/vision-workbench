"""The files and output that docs/standalone.md shows.

`python tests/guide.py <folder>` writes the files its reader makes. CI uses that to follow the guide
in a container.
"""

import re
import sys
from pathlib import Path

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "standalone.md"

# A line that starts with a file name in backticks, then a code block.
FILE_BLOCK = re.compile(
    r"^`([\w./-]+\.\w+|[\w./-]+/Dockerfile)`[^\n]*\n\n```\w+\n(.*?)^```$", re.M | re.S
)


def guide_blocks() -> dict[str, str]:
    """Every code block that the guide names a file for. Those under out/ are results."""
    return dict(FILE_BLOCK.findall(GUIDE.read_text(encoding="utf-8")))


def write_guide_files(folder: Path) -> None:
    for name, text in guide_blocks().items():
        if name.startswith("out/"):
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write_guide_files(Path(sys.argv[1]))
