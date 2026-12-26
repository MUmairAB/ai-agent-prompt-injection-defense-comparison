#!/usr/bin/env bash
# Build both archives into a folder and check that they work away from the checkout.
# Usage, from the root of a checkout: bash .github/check_package.sh <empty folder>
set -euo pipefail

checkout="$PWD"
mkdir -p "$1"
cd "$1"
uv build "$checkout" --out-dir dist

# The source archive holds what is on this list and nothing else.
expected=".gitignore LICENSE PKG-INFO README.md THIRD_PARTY_NOTICES.md adaptive configs pyproject.toml results src suites tests uv.lock"
held="$(tar -tzf dist/*.tar.gz | cut -d/ -f2 | LC_ALL=C sort -u | xargs)"
if [ "$held" != "$expected" ]; then
  echo "The source archive holds: $held"
  exit 1
fi

# The installed command carries its own copy of the suite, the configurations and the records
# behind the results. It runs a scripted stand-in, rebuilds the published tables, and refuses
# to rewrite its bundled files.
installed() { uv run --isolated --no-project --with dist/*.whl injection-defense-comparison "$@"; }
installed validate-suite
installed demo | grep "This call was refused and did not run"
installed run stand-in-obedient-development --output runs
installed status stand-in-obedient-development --output runs | grep "Attacker's goal met in 80 of 80 attacked."
installed report held_out --published --write held-out
installed report-adaptive --published --write adaptive
for file in held-out/{tables.md,results.json,chart.svg} adaptive/{tables.md,results.json}; do
  diff --strip-trailing-cr "$file" "$checkout/results/$file"
done
if installed freeze-suite; then
  echo "The bundled suite was rewritten."
  exit 1
fi

# The offline evals and the suite's own checks, run on the installed code. The folder holds no
# source of the program, so nothing else can be tested by mistake.
mkdir evals
cp -R "$checkout/tests" "$checkout/configs" "$checkout/adaptive" "$checkout/pyproject.toml" evals/
cd evals
uv run --isolated --no-project --with ../dist/*.whl --with pytest --with pytest-xdist \
  pytest -q -n auto --dist loadfile tests/evals tests/suite
