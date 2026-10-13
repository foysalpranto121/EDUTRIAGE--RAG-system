"""
pipeline_adapter – Django side of the pipeline contract (plan §3.1, §7.4).

This package is NOT a Django app (no models, no migrations).  It is imported by:
  • Huey job functions (to run the pipeline and persist results)
  • The health endpoint (to check worker status)
  • The system registry (to map system keys to pipeline callables)

The trace sink defined here writes TraceStep rows to PostgreSQL as the pipeline runs.
"""
