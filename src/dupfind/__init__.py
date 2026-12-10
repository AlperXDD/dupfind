"""dupfind - find duplicate files by content, reading as little as possible."""

from .scan import DuplicateGroup, ScanStats, find_duplicates, iter_files

__all__ = ["DuplicateGroup", "ScanStats", "find_duplicates", "iter_files"]
__version__ = "0.1.0"
