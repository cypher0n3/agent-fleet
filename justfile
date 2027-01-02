set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

root_dir := justfile_directory()

# The one gate: every check the repository requires.
ci: lint-md scan-private check-contracts check-pi-plugin test
    @:

# Link the shared custom markdownlint rules as .markdownlint-rules, from DOCS_AS_CODE_TOOLS or a local clone.
install-markdownlint:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    url=https://github.com/cypher0n3/docs-as-code-tools.git
    repo=.markdownlint-repo
    # A shared checkout named by DOCS_AS_CODE_TOOLS replaces the local clone; it is pulled when older than a day.
    if [ -n "${DOCS_AS_CODE_TOOLS:-}" ]; then
        repo="$DOCS_AS_CODE_TOOLS"
        [ -d "$repo/markdownlint-rules" ] || {
            echo "Error: DOCS_AS_CODE_TOOLS=$repo holds no docs-as-code-tools checkout; clone $url there or unset it." >&2
            exit 1
        }
        stamp="$(git -C "$repo" rev-parse --path-format=absolute --git-path FETCH_HEAD)"
        if [ -z "$(find "$stamp" -mmin -1440 2>/dev/null)" ]; then
            git -C "$repo" pull --ff-only || echo "Warning: could not fast-forward $repo; keeping its current rules." >&2
        fi
    elif [ ! -d "$repo" ]; then
        git clone --depth 1 "$url" "$repo"
        echo "Hint: set DOCS_AS_CODE_TOOLS to a shared docs-as-code-tools checkout to skip this clone in each repository." >&2
    else
        git -C "$repo" pull --ff-only || echo "Warning: could not fast-forward $repo; keeping its current rules." >&2
    fi
    ln -sfn "$repo/markdownlint-rules" .markdownlint-rules

# Markdown lint of every tracked document, or only the given paths; fails when nothing is linted.
lint-md *PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -e .markdownlint-rules ] || just install-markdownlint
    if [ "$#" -eq 0 ]; then
        mapfile -d '' paths < <(git ls-files -z -co --exclude-standard -- '*.md')
    else
        paths=("$@")
    fi
    [ "${#paths[@]}" -gt 0 ] || { echo "Error: no Markdown files to lint." >&2; exit 1; }
    for p in "${paths[@]}"; do [ -f "$p" ] || { echo "Error: $p is not a file." >&2; exit 1; }; done
    markdownlint-cli2 -- "${paths[@]}"

# Fail when a committed file holds a home-folder path with a user name, or a private name from the pattern file.
# Both scans print file names only, so a matching name is never shown.
scan-private:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    # Submodules run their own scan, so their entries (folders, not files) are left out.
    mapfile -d '' all < <(git ls-files -z -co --exclude-standard)
    mapfile -t subs < <(git config -f .gitmodules --get-regexp '\.path$' 2>/dev/null | awk '{print $2}')
    files=()
    for f in "${all[@]}"; do
      skip=0
      for sub in "${subs[@]}"; do [ "$f" = "$sub" ] && skip=1; done
      [ "$skip" -eq 1 ] || files+=("$f")
    done
    # grep exits 1 for no match; anything higher is a read or pattern error and fails the scan.
    list() {
        local status=0 out
        out=$(mktemp)
        grep -lZE "$@" -- "${files[@]}" > "$out" || status=$?
        [ "$status" -le 1 ] || { rm -f "$out"; echo "Error: scan-private could not read the files or the patterns." >&2; exit 2; }
        listed=()
        mapfile -d '' listed < "$out"
        rm -f "$out"
    }
    home='/(home|Users)/[A-Za-z0-9._-]+'
    sample='^/(home|Users)/(me|user|example)/?$'
    list "$home"
    hits=()
    for f in "${listed[@]}"; do
        found=$(grep -oE "$home/?" -- "$f") || { echo "Error: scan-private could not read $f." >&2; exit 2; }
        if grep -qvE "$sample" <<<"$found"; then hits+=("$f"); fi
    done
    if [ "${#hits[@]}" -gt 0 ]; then
        printf '%s\n' "${hits[@]}"
        echo "Error: a home-folder path with a user name is committed in the files above." >&2
        exit 1
    fi
    patterns="${PRIVATE_PATTERNS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/private-patterns.txt}"
    if [ -f "$patterns" ]; then
        list -f "$patterns"
        if [ "${#listed[@]}" -gt 0 ]; then
            printf '%s\n' "${listed[@]}"
            echo "Error: a private name is committed in the files above." >&2
            exit 1
        fi
    elif [ -n "${CI:-}" ]; then
        echo "Error: scan-private: no pattern file in CI; set the PRIVATE_PATTERNS secret." >&2
        exit 1
    else
        echo "scan-private: skipped: no pattern file at $patterns"
    fi

# flake8 and pylint over the given Python files, or every tracked one, after a scan that fails on any suppression comment.
lint-python *PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    if [ "$#" -eq 0 ]; then
        mapfile -d '' paths < <(git ls-files -z -co --exclude-standard -- '*.py')
        # The tests/ submodule holds its own files, which this repository's listing does not show.
        if [ -e tests/.git ]; then
            mapfile -d '' inner < <(git -C tests ls-files -z -co --exclude-standard -- '*.py')
            for f in "${inner[@]}"; do paths+=("tests/$f"); done
        fi
    else
        paths=("$@")
    fi
    [ "${#paths[@]}" -gt 0 ] || { echo "Error: no Python files to lint." >&2; exit 1; }
    for p in "${paths[@]}"; do [ -f "$p" ] || { echo "Error: $p is not a file." >&2; exit 1; }; done
    python3 scripts/check_suppressions.py "${paths[@]}"
    uv run --no-project --with flake8 --with pylint --with pyyaml --with jsonschema --with pydantic --with pytest --with pytest-bdd bash -c 'flake8 "$@" && pylint --rcfile=.pylintrc "$@"' lint "${paths[@]}"

# Check each file-format schema: valid JSON Schema, inside the schema_lite subset, indexed, and accepting its example.
check-contracts: check-public-contracts check-crosshair
    uv run --no-project --with pyyaml --with jsonschema --with pydantic python3 scripts/check_contracts.py

# Write each file kind's JSON Schema from its Pydantic model in contracts/.
gen-schemas:
    uv run --no-project --with pyyaml --with pydantic python3 scripts/gen_schemas.py

# Type-check and test the pi plugin, offline, against pi's real session code and a stand-in model.
check-pi-plugin:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -d node_modules ] && [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
    npm run --silent typecheck
    npm run --silent test

# Run the test suite's own gate from the tests/ submodule, which a plain clone does not fetch.
test:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -f tests/justfile ] || { echo "Error: tests/ is missing; run: git submodule update --init tests" >&2; exit 1; }
    if find tests -name 'test_*.py' -not -path '*/.git/*' | grep -q .; then
      just --justfile tests/justfile --working-directory tests ci
    else
      just --justfile tests/justfile --working-directory tests scan-private
      echo "test: tests/ holds no test files yet"
    fi

# Run the given test files or folders (paths as in the checkout, such as tests/scripts/test_x.py) without the coverage floor.
test-one +PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -f tests/justfile ] || { echo "Error: tests/ is missing; run: git submodule update --init tests" >&2; exit 1; }
    just --justfile tests/justfile --working-directory tests run "$@"

# Check that each requirement id is traced by a specification section, a feature scenario, and a test; options: --ids IDS, --prefix P, --features, --strict.
check-traceability *ARGS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    python3 scripts/check_traceability.py "$@"

# Fail when a generated entry bootstrap block of a tool differs from its source copy (R-LIB-002).
check-bootstrap:
    python3 agent-fleet-lib/scripts/sync_bootstrap.py --check

# Fail when a public function states no PEP 316 pre: and post: lines or leading asserts; PATHS default to the shipped skill scripts (R-LIB-071).
check-public-contracts *PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    python3 scripts/check_public_contracts.py "$@"

# Fail when CrossHair finds an input that breaks a function contract (lib: The Gate, step 6).
# PATHS are files or folders, each run on a scratch copy of the checkout so no run can touch it. With none, only the
# Python modules under a skill's `scripts` folder that changed since the merge base with the target branch are checked:
# the base ref in hosted checks, else the branch's upstream (unless that is its own pushed copy), else origin/main.
# When no such module changed it says so and passes; when no base can be found it runs check-crosshair-all instead.
# Each condition gets 3 seconds.
check-crosshair *PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    if [ "$#" -gt 0 ]; then
      scratch="$(mktemp -d)"
      trap 'rm -rf "$scratch"' EXIT
      tar --exclude=./.git --exclude=./tests -cf - . | tar -xf - -C "$scratch"
      cd "$scratch"
      for path in "$@"; do
        uv run --no-project --with crosshair-tool crosshair check --per_condition_timeout=3 "$path"
      done
      exit 0
    fi
    if [ -n "${GITHUB_BASE_REF:-}" ]; then
      ref="origin/$GITHUB_BASE_REF"
    else
      branch="$(git rev-parse --abbrev-ref HEAD)"
      ref="$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)"
      if [ -z "$ref" ] || [ "$ref" = "origin/$branch" ]; then ref=origin/main; fi
    fi
    if ! base="$(git merge-base HEAD "$ref" 2>/dev/null)"; then
      echo "check-crosshair: no merge base with $ref; checking the whole library." >&2
      exec just check-crosshair-all
    fi
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    # Each command runs on its own line, so a failure stops the recipe instead of reading as "nothing changed".
    git -c core.quotepath=off diff -z --name-only --diff-filter=ACMR "$base" >"$work/changed"
    git -c core.quotepath=off ls-files -z -o --exclude-standard >>"$work/changed"
    if [ "$base" = "$(git rev-parse HEAD)" ] && [ ! -s "$work/changed" ]; then
      echo "check-crosshair: nothing differs from $ref, so the change cannot be told apart; checking the whole library." >&2
      exec just check-crosshair-all
    fi
    python3 scripts/select_crosshair_paths.py <"$work/changed" >"$work/modules"
    mapfile -d '' -t modules <"$work/modules"
    if [ "${#modules[@]}" -eq 0 ]; then
      echo "check-crosshair: no Python module under a scripts folder changed since $ref; nothing to check."
      exit 0
    fi
    echo "check-crosshair: checking ${#modules[@]} changed module(s) since $ref."
    exec just check-crosshair "${modules[@]}"

# Run CrossHair on every shipped `scripts` folder (each skill folder with a SKILL.md, the library included); the nightly job runs this.
check-crosshair-all:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    paths=()
    for skill in */SKILL.md; do paths+=("$(dirname "$skill")/scripts"); done
    exec just check-crosshair "${paths[@]}"
