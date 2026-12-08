"""Tidy: recycle-bin-safe folder tidy and exact duplicate finder for CacheFlow.

Safety contract: nothing in this package permanently deletes user files. Duplicates go to
the Windows Recycle Bin, sorted files are moved with no-overwrite renames, and every change
is journaled so it can be undone. ``tests/test_tidy_safety.py`` enforces this by parsing
every module in the package.
"""
