"""The hashes a binding method gives an image"""

from __future__ import annotations

from typing import NewType

PixelHash = NewType("PixelHash", str)
"""An lxx-pixels/1 hash: sha256 lowercase"""
