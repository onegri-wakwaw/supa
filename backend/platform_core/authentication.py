"""Compatibility module alias for the identity authentication implementation.

Aliasing the module (rather than copying names) preserves monkeypatching and
runtime instrumentation through the historical import path.
"""
import sys

from .identity import authentication as _implementation

sys.modules[__name__] = _implementation
