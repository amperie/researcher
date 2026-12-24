# Tested development constraints

`py312-linux.txt` pins the resolved graph/test environment exercised on
CPython 3.12, Linux x86_64. These are version constraints, not a universal
cross-platform lock or hashes of distribution files. Nothing in this file
adds a dependency to the base SDK.

From a fresh checkout:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -c constraints/py312-linux.txt -e '.[graph,test]'
python -m pip check
python -m coverage run -m pytest -q tests navigator
python -m coverage combine
python -m coverage report --skip-covered
```

The previous unconstrained editable install still works on supported
environments. Wheel and sdist are the dependency-free campaign SDK plus
its schemas and optional queue API; the graph and Explorer run from the
checkout with the graph extra. Provider runtimes and remote worker
environments have their own separate dependencies and locks; a controller
constraints file cannot attest to them.

To upgrade, resolve the graph/test extras in an empty Python 3.12 Linux
environment, use `python -m pip list --format=json` and regenerate sorted
exact pins excluding pip, build bootstrap tools and the editable
`researcher` project. Review changes, test a second clean installation and
run the full compatibility and end-to-end checks before committing. Keep the
new environment evidence with experiment reproducibility records; do not
change live workers automatically.
