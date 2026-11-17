"""DecideSQL: semantic SQL on DuckDB whose predicates are answered by calibrated decision models."""

from .engine import DecideSQL, as_question

__all__ = ["DecideSQL", "as_question"]
__version__ = "0.1.0"
