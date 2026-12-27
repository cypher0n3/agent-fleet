set shell := ["bash", "-euo", "pipefail", "-c"]

root_dir := justfile_directory()
lib_scripts := root_dir / "skills/agent-fleet-lib/scripts"
venv := env("VENV", root_dir / ".venv")

# The one gate (R-IMPL-004): every check the repository requires.
ci: lint-python lint-md check-bootstrap scan-private test
    @:

# Create the virtual environment (.venv, or $VENV) with the lint and coverage tools from requirements-dev.txt.
venv:
    python3 -m venv "{{ venv }}"
    "{{ venv }}/bin/python" -m pip install --quiet -r "{{ root_dir }}/requirements-dev.txt"

# flake8 and pylint over the code and the tests; no suppression comment may exist (R-IMPL-007).
lint-python:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -d "{{ venv }}/bin" ] && PATH="{{ venv }}/bin:$PATH"
    if grep -rEn --include='*.py' '#[[:space:]]*(noqa|pylint:|type:[[:space:]]*ignore|pragma)' skills tests; then
        echo "Error: suppression comments are not allowed." >&2
        exit 1
    fi
    files=$(git ls-files -co --exclude-standard '*.py')
    flake8 $files
    pylint --rcfile=.pylintrc $files

# Install the markdownlint custom rules into .markdownlint-rules.
install-markdownlint:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    if [ ! -d .markdownlint-repo ]; then
        git clone --depth 1 https://github.com/cypher0n3/docs-as-code-tools.git .markdownlint-repo
    fi
    ln -sfn .markdownlint-repo/markdownlint-rules .markdownlint-rules

# Markdown lint of every document; pass paths to lint only those.
lint-md *PATHS:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -e .markdownlint-rules ] || just install-markdownlint
    if [ -n "{{ PATHS }}" ]; then markdownlint-cli2 {{ PATHS }}; else markdownlint-cli2 '**/*.md'; fi

# The generated entry bootstrap blocks equal their source copy.
check-bootstrap:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -d "{{ venv }}/bin" ] && PATH="{{ venv }}/bin:$PATH"
    python3 "{{ lib_scripts }}/sync_bootstrap.py" --check "{{ root_dir }}/skills" > /dev/null

# No tracked file holds a home-folder path with a user name (R-PKG-008); `me`, `user`, and `example` are
# placeholders, not user names. Patterns for private repository,
# agent, host, and fleet names are never committed; a local file supplies them: PRIVATE_PATTERNS_FILE, else
# ${XDG_CONFIG_HOME:-~/.config}/agent-fleet/private-patterns.txt (OQ-08).
scan-private:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    files=$(git ls-files -co --exclude-standard)
    hits=$(grep -En '/(home|Users)/[a-z]' $files | grep -Ev '/(home|Users)/(me|user|example)/' || true)
    if [ -n "$hits" ]; then
        echo "$hits"
        echo "Error: a home-folder path with a user name is committed." >&2
        exit 1
    fi
    patterns="${PRIVATE_PATTERNS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/private-patterns.txt}"
    if [ -f "$patterns" ]; then
        # -l lists file names only, so a matching private name is never printed (OQ-08).
        matched=$(grep -lEf "$patterns" $files || true)
        if [ -n "$matched" ]; then
            echo "$matched"
            echo "Error: a private name is committed in the files above." >&2
            exit 1
        fi
    else
        echo "scan-private: skipped: no pattern file at $patterns"
    fi

# The unit tests with line and branch coverage; the bar is 100 percent (R-IMPL-006).
test:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    [ -d "{{ venv }}/bin" ] && PATH="{{ venv }}/bin:$PATH"
    coverage run -m unittest discover -s tests -t . -q
    coverage report
