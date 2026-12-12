"""Shared test setup."""
import sys

if sys.platform == "win32":
    # Windows' asyncio event loop needs a local socket pair, which the Home
    # Assistant test plugin's socket blocker would refuse. Linux CI is unaffected.
    import pytest_socket

    pytest_socket.disable_socket = lambda *args, **kwargs: None
