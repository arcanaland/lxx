"""Hashes of whole files"""

from __future__ import annotations

from typing import NewType

FileSha256 = NewType("FileSha256", str)
"""The sha256 of a file's bytes, lowercase hex"""
