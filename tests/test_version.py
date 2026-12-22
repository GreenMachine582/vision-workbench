from importlib.metadata import version

import vision_workbench


def test_package_metadata_uses_the_module_version() -> None:
    assert vision_workbench.__version__ == version("vision-workbench")
