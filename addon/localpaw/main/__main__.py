"""`python3 -m localpaw.main`, which is what the add-on's Dockerfile runs.

The console script declared in `pyproject.toml` calls `main()` directly; this is
the same entry point for the module form, so both paths start identically.
"""
from localpaw.main import main

if __name__ == "__main__":
    main()
