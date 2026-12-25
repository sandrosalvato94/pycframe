"""PyCFrame: generate C99 data types from a Python description of serial protocol messages."""

from importlib.metadata import version

from pycframe.packet import Enum, Packet, Protocol

__all__ = ["Enum", "Packet", "Protocol", "__version__"]

__version__ = version("pycframe")
