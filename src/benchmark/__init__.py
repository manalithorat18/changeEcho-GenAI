"""Mutation-based benchmark harness for evaluating test-selection strategies.

Pipeline:
  1. ``mutator``  - enumerate single-token mutations in a project's source files.
  2. ``runner``   - run the full pytest suite on the baseline and on every mutant
                    (ground truth = tests that pass on baseline and fail on mutant).
  3. ``signals``  - compute dependency / trace / semantic signals for each mutant
                    using only information available *before* running tests on it.
  4. ``strategies`` + ``metrics`` - rank tests per strategy, score against ground truth.
"""
