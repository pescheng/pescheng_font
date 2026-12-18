"""Pescheng Font engine (KurdiFont) – add full Kurdish (Sorani/Kurmanji) support to Arabic fonts."""
from .builder import Converter, ConversionError, Options, Report, convert

__version__ = "2.3.4"
__all__ = ["Converter", "ConversionError", "Options", "Report", "convert"]
