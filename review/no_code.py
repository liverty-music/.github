"""Decide whether the diff in review scope changes only comments and images.

The scope is the whole pull request, or the commits pushed since its last
review. claude-review.yml gives such a diff the single-session review
(code-single.md), because the review agents find nothing to launch on it and
the gate that requires them then fails the check.

Reads the diff on stdin and prints one line: `no-code`, or
`code: <the first reason found>`. A non-zero exit means the question could not
be answered, and the workflow reviews the diff as code.

A changed line passes when it is blank or a whole-line comment that no tool
reads as an instruction:

- `//` in TypeScript, JavaScript, Go and proto. Known limit: such a line inside
  a multi-line string or JSX text is read as a comment; the diff alone cannot
  tell.
- `#` in YAML. The diff cannot show whether a `#` line sits inside a block
  scalar such as a `run: |` script, where it is part of a value, so each changed
  YAML file is also read before and after: both must produce the same YAML
  tokens, which carry every key and value and no comment.

An image file (a screenshot baseline, for example) passes when it is added,
changed or deleted: its diff says only `Binary files ... differ`. SVG is text
that can hold a script, so it counts as code. A rename or a mode change of an
image counts as code, like that of any other file.
"""

import argparse
import re
import subprocess
import sys
from urllib.parse import quote

import yaml

SLASH_FILE = re.compile(r"\.(ts|tsx|js|jsx|mjs|cjs|go|proto)$")
YAML_FILE = re.compile(r"\.(yml|yaml)$")
IMAGE_FILE = re.compile(r"\.(png|jpe?g|gif|webp|avif|ico)$")
BLANK = re.compile(r"^[ \t]*$")

# `//` followed by a space or the end of the line, so `///` (triple-slash
# directive), `//export` and `//line` are not plain comments.
SLASH_COMMENT = re.compile(r"^[ \t]*//([ \t]|$)")
SLASH_DIRECTIVES = (
    re.compile(r"^[ \t]*//[ \t]*(go:|nolint|c8 |\+build|#)"),
    # Any `// @...` line other than `// @spec`.
    re.compile(r"^[ \t]*//[ \t]*@(?!spec[ \t])"),
    re.compile(r"-(disable|enable|ignore)|ignore (next|start|stop|file)|expect-error|eslint|prettier|biome|istanbul"),
)

# `#` (or a run of them) followed by a space or the end of the line, so
# `#cloud-config` and `#!/bin/sh` are not plain comments.
HASH_COMMENT = re.compile(r"^[ \t]*#+([ \t]|$)")
HASH_DIRECTIVES = (
    # Annotations (`@param`, `+kubebuilder`, `$schema`, `{"$imagepolicy": ...}`).
    re.compile(r"^[ \t]*#+[ \t]*(@(?!spec[ \t])|\+|\$|\{)"),
    # Comments that open with the name of the tool that reads them.
    re.compile(
        r"^[ \t]*#+[ \t]*(renovate:|yaml-language-server:|yamllint |zizmor:|actionlint|shellcheck |"
        r"checkov:|kics-scan|trivy:|nosemgrep|ratchet:|x-release-please)"
    ),
    # Suppressions, wherever they stand in the line.
    re.compile(r"[\w]-(disable|enable|ignore)\b|\b(gitleaks|checkov|trivy):(allow|skip|ignore)"),
)

# Header lines of a file section that mean more than edited lines changed.
STRUCTURAL = ("rename", "copy", "new mode", "old mode", "deleted file", "new file", "Binary", "GIT binary")
# Those of them that an image file may have.
IMAGE_STRUCTURAL = ("deleted file", "new file", "Binary")


def is_plain_comment(line, comment, directives):
    return bool(comment.match(line)) and not any(d.search(line) for d in directives)


def yaml_tokens(text):
    """Every YAML token of a file without its position. Comments are not tokens."""
    return [
        (type(token).__name__, {k: v for k, v in vars(token).items() if not k.endswith("_mark")})
        for token in yaml.scan(text, Loader=yaml.SafeLoader)
    ]


def classify(diff, read):
    """Return `no-code` or `code: <reason>`.

    `read(side, path)` returns a file's text, `side` being `base` or `head`.
    """
    path = None
    in_hunk = False
    yaml_paths = []
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            header = re.match(r"^diff --git a/(.+) b/\1$", line)
            if not header:
                return f"code: renamed or unusual path: {line}"
            path = header.group(1)
            in_hunk = False
            if YAML_FILE.search(path):
                yaml_paths.append(path)
        elif line.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            if IMAGE_FILE.search(path) and line.startswith(IMAGE_STRUCTURAL):
                continue
            if line.startswith(STRUCTURAL):
                return f"code: {path}: {line}"
        elif line.startswith(("+", "-")):
            changed = line[1:].rstrip("\r")
            if BLANK.match(changed):
                continue
            if SLASH_FILE.search(path):
                plain = is_plain_comment(changed, SLASH_COMMENT, SLASH_DIRECTIVES)
            elif YAML_FILE.search(path):
                plain = is_plain_comment(changed, HASH_COMMENT, HASH_DIRECTIVES)
            else:
                plain = False
            if not plain:
                return f"code: {path}: not a plain comment: {changed.strip()[:80]}"
    if path is None:
        return "code: no file in the diff"

    for yaml_path in yaml_paths:
        try:
            same = yaml_tokens(read("base", yaml_path)) == yaml_tokens(read("head", yaml_path))
        except yaml.YAMLError:
            return f"code: {yaml_path}: not parseable as YAML"
        if not same:
            return f"code: {yaml_path}: a YAML value changed (a `#` line inside a block scalar, such as a run: script)"
    return "no-code"


def github_reader(repo, base, head):
    """Read files at the head commit and at its merge base with the base branch."""

    def gh(*args):
        return subprocess.run(["gh", "api", *args], check=True, capture_output=True, encoding="utf-8").stdout

    refs = {"head": head}

    def read(side, path):
        if side == "base" and "base" not in refs:
            refs["base"] = gh(f"repos/{repo}/compare/{base}...{head}", "--jq", ".merge_base_commit.sha").strip()
        return gh(
            f"repos/{repo}/contents/{quote(path)}?ref={refs[side]}",
            "-H",
            "Accept: application/vnd.github.raw+json",
        )

    return read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--base", required=True, help="base commit of the diff in scope")
    parser.add_argument("--head", required=True, help="head commit of the pull request")
    args = parser.parse_args()
    diff = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    print(classify(diff, github_reader(args.repo, args.base, args.head)))


if __name__ == "__main__":
    main()
