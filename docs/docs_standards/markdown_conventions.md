# Markdown Conventions

## Overview

This repository lints every Markdown file with `markdownlint-cli2`, using the built-in rules plus the custom rules from [docs-as-code-tools](https://github.com/cypher0n3/docs-as-code-tools).
The configuration lives in `.markdownlint.yml` and `.markdownlint-cli2.jsonc` at the repository root, and agents do not edit either file.
The custom rules are installed into `.markdownlint-rules/`, which git ignores.

## Prose Formatting

Documentation prose follows one sentence per line, with no hard wrapping inside a sentence.
Line length is effectively unlimited, so a long sentence stays on one line and a diff shows exactly which sentence changed.

- Write in US English.
- Use ASCII characters only, outside code spans and fenced code.
  Write a hyphen rather than an em dash, and straight quotes rather than curly quotes.
- Use dashes for unordered list items, never asterisks.
- Use fenced code blocks with a language label, never indented code blocks.
- Write plain language that follows ISO 24495-1: short sentences, direct wording, and no jargon without a definition.

## Document Structure

Every document opens with a single H1 and puts content under every heading it introduces.

- Only badges or a table of contents may sit between the H1 and the first H2.
- An H2 or deeper heading must have at least one line of content directly beneath it, before any subheading.
- Headings use AP-style title case and must not repeat, even after case and whitespace are normalized.
- Do not use a bold line or a short line ending in a colon as a pseudo-heading.
  Promote it to a real heading, or write it as a full sentence.
- Keep a document under 1500 lines.

## Tables and Links

Use lists rather than pipe tables.
Internal links are relative paths to files in this repository, and a heading anchor follows the usual GitHub slug of the heading text.
A link must be updated when the heading it points at is reworded.

## Running the Checks

Install the custom rules once by linking or copying the rule folder to `.markdownlint-rules/`.
Then run `markdownlint-cli2 --fix "docs/**/*.md" README.md` from the repository root, and fix what it reports by hand.
