# Deliberately (almost) empty: a root-level conftest.py makes pytest insert
# this directory into sys.path, so `pytest` (the bare console script, which —
# unlike `python -m pytest` — does not add the cwd) can import the `app`
# package inside the container without installing it.
