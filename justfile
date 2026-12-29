set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

root_dir := justfile_directory()

# The one gate: every check the repository requires.
ci: lint-md scan-private check-verbatim test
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

# Fail when a skill's SKILL.md or references/*.md differ from dotagents' public main, which is their source.
# DOTAGENTS_DIR names a checkout of that main; without it, a shallow clone goes to tmp/dotagents.
check-verbatim:
    #!/usr/bin/env bash
    set -euo pipefail
    cd "{{ root_dir }}"
    src="${DOTAGENTS_DIR:-}"
    if [ -z "$src" ]; then
      src=tmp/dotagents
      rm -rf "$src"
      git clone -q --depth 1 https://github.com/cypher0n3/dotagents.git "$src"
    fi
    status=0
    for skill in agent-fleet decision-log herdr task-management work-log; do
      # Only the Markdown text is copied: SKILL.md and references/*.md, at any depth (Q-VERBATIM-SCOPE).
      while IFS= read -r -d '' rel; do
        if [ ! -f "$src/skills/$skill/$rel" ] || [ ! -f "$skill/$rel" ]; then
          echo "Missing on one side: $skill/$rel"; status=1
        elif ! cmp -s "$src/skills/$skill/$rel" "$skill/$rel"; then
          echo "Files differ: $skill/$rel"; status=1
        fi
      done < <(for side in "$src/skills/$skill" "$skill"; do
                 (cd "$side" 2>/dev/null && { [ ! -f SKILL.md ] || printf 'SKILL.md\0'; find references -name '*.md' -print0 2>/dev/null; })
               done | sort -zu)
    done
    [ "$status" -eq 0 ] || { echo "Error: copy the files above unchanged from dotagents; change them there first." >&2; exit 1; }
    echo "check-verbatim: all skill text matches dotagents"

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
