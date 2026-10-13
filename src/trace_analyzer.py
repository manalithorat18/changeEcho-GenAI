"""
Trace Analyzer module: Dynamically traces test executions using sys.settrace
to build test-to-function invocation maps.
"""
import importlib
import inspect
import sys
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set


@dataclass
class TraceMatrix:
    test_traces: Dict[str, Set[str]] = field(default_factory=dict) # test_name -> set of executed function names
    function_to_tests: Dict[str, Set[str]] = field(default_factory=dict) # func_name -> set of tests that called it


class ExecutionTracer:
    """Captures runtime call traces of tests."""

    def __init__(self, target_module_prefix: Optional[str] = "examples"):
        self.target_module_prefix = target_module_prefix
        self.matrix = TraceMatrix()

    def trace_test_function(self, test_name: str, test_func: Callable, *args, **kwargs) -> Set[str]:
        """Executes a single test callable with sys.settrace enabled to capture called functions."""
        called_functions: Set[str] = set()

        def trace_calls(frame, event, arg):
            if event == "call":
                func_name = frame.f_code.co_name
                # Check module/file to avoid standard library clutter
                module_name = frame.f_globals.get("__name__", "")
                if not self.target_module_prefix or self.target_module_prefix in module_name:
                    called_functions.add(func_name)
            return trace_calls

        old_trace = sys.gettrace()
        sys.settrace(trace_calls)
        try:
            test_func(*args, **kwargs)
        except Exception:
            # We record traces even if test throws or fails
            pass
        finally:
            sys.settrace(old_trace)

        # Store in matrix
        self.matrix.test_traces[test_name] = called_functions
        for fn in called_functions:
            self.matrix.function_to_tests.setdefault(fn, set()).add(test_name)

        return called_functions

    def compute_trace_scores(
        self,
        modified_functions: List[str],
        affected_functions: Dict[str, int]
    ) -> Dict[str, float]:
        """
        Computes dynamic relevance score for each test based on whether it
        directly or indirectly executed modified or affected functions.
        Score formula:
        - 1.0 if the test directly executed any modified function.
        - 0.7 if the test executed a 1-hop caller.
        - 0.4 if the test executed a 2-hop caller.
        - 0.0 otherwise.
        """
        trace_scores: Dict[str, float] = {}

        for test_name, executed in self.matrix.test_traces.items():
            max_score = 0.0
            for fn in executed:
                if fn in modified_functions:
                    max_score = max(max_score, 1.0)
                elif fn in affected_functions:
                    distance = affected_functions[fn]
                    score = 1.0 / (1.0 + (distance * 0.8))
                    max_score = max(max_score, round(score, 3))
            trace_scores[test_name] = max_score

        return trace_scores
