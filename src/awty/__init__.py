"""are-we-there-yet: Eval & verification harness for coding agents."""

from importlib.metadata import PackageNotFoundError, version

__all__ = ["__version__"]

try:
    __version__ = version("are-we-there-yet")
except PackageNotFoundError:
    __version__ = "1.0.1"
