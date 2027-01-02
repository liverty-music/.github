"""Tests of review/no_code.py, which picks the review a pull request gets.

    python3 scripts/test_no_code.py -v

The diffs are produced by `git diff`, so they have the shape the workflow reads.
"""

import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "review"))

from no_code import classify  # noqa: E402

WORKFLOW = """\
name: Deploy
# Builds the image.
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: |
          # Resolve the parent image.
          echo "resolving"
"""


def verdict(path, before, after):
    """Classify the change of one file from `before` to `after`."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp)

        def git(*args):
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
            return subprocess.run(
                ["git", "-C", tmp, *identity, *args], check=True, capture_output=True, encoding="utf-8"
            ).stdout

        git("init", "-q")
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(before)
        git("add", "-A")
        git("commit", "-qm", "before")
        file.write_text(after)
        diff = git("diff", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
        files = {"base": before, "head": after}
        return classify(diff, lambda side, _path: files[side])


class YamlTest(unittest.TestCase):
    path = ".github/workflows/push-image.yaml"

    def assert_no_code(self, before, after):
        self.assertEqual(verdict(self.path, before, after), "no-code")

    def assert_code(self, before, after):
        self.assertRegex(verdict(self.path, before, after), "^code: ")

    def test_added_comment_lines_are_no_code(self):
        self.assert_no_code(
            WORKFLOW,
            WORKFLOW.replace(
                "# Builds the image.\n",
                "# Builds the image.\n#\n# A push event that is never delivered (#1248) leaves no image.\n\n",
            ),
        )

    def test_comment_that_mentions_disabled_is_no_code(self):
        self.assert_no_code(WORKFLOW, WORKFLOW.replace("# Builds the image.", "# The sidecar is disabled."))

    def test_changed_command_in_a_run_script_is_code(self):
        self.assert_code(WORKFLOW, WORKFLOW.replace('echo "resolving"', 'echo "resolving the parent"'))

    def test_changed_comment_inside_a_run_script_is_code(self):
        result = verdict(self.path, WORKFLOW, WORKFLOW.replace("# Resolve the parent image.", "# Find it."))
        self.assertIn("a YAML value changed", result)

    def test_comment_added_to_a_block_scalar_far_from_its_key_is_code(self):
        # The `run: |` line is outside the hunk: only the file content shows it.
        script = "key: |\n" + "".join(f"  line {i}\n" for i in range(20))
        self.assert_code(script, script + "  # data, not a comment\n")

    def test_comment_after_a_block_scalar_is_no_code(self):
        self.assert_no_code(WORKFLOW, WORKFLOW + "# The end.\n")

    def test_changed_value_is_code(self):
        self.assert_code(WORKFLOW, WORKFLOW.replace("ubuntu-latest", "ubuntu-24.04"))

    def test_commented_out_key_is_code(self):
        self.assert_code(WORKFLOW, WORKFLOW.replace("    runs-on:", "    # runs-on:"))

    def test_directive_comments_are_code(self):
        for directive in (
            "# renovate: datasource=docker depName=postgres",
            "# yaml-language-server: $schema=https://example.com/schema.json",
            "# yamllint disable-line rule:line-length",
            "# zizmor: ignore[unpinned-uses]",
            "# checkov:skip=CKV_K8S_1: reason",
            "# @param replicas Number of replicas",
            '# {"$imagepolicy": "flux-system:app"}',
            "# ai-review-ignore",
            "#cloud-config",
        ):
            with self.subTest(directive):
                self.assert_code(WORKFLOW, directive + "\n" + WORKFLOW)

    def test_unparseable_yaml_is_code(self):
        broken = 'a: "unterminated\n'
        self.assertIn("not parseable", verdict(self.path, broken, "# Note.\n" + broken))


class OtherFilesTest(unittest.TestCase):
    def test_slash_comment_is_no_code(self):
        self.assertEqual(verdict("a.ts", "const a = 1\n", "// @spec a#b\n// Note.\nconst a = 1\n"), "no-code")

    def test_code_line_is_code(self):
        self.assertRegex(verdict("a.ts", "const a = 1\n", "const a = 2\n"), "^code: ")

    def test_slash_directives_are_code(self):
        for directive in (
            "// @ts-ignore",
            "// eslint-disable-next-line",
            "//go:generate x",
            "/// <reference />",
            "// biome-ignore lint",
            "//export Foo",
        ):
            with self.subTest(directive):
                self.assertRegex(verdict("a.ts", "x\n", directive + "\nx\n"), "^code: ")

    def test_removed_line_that_starts_with_dashes_is_code(self):
        self.assertRegex(verdict("a.go", "-- x\ny\n", "y\n"), "^code: ")

    def test_hash_comment_in_another_file_type_is_code(self):
        self.assertRegex(verdict("run.sh", "echo\n", "# Note.\necho\n"), "^code: ")

    def test_new_file_is_code(self):
        diff = "diff --git a/a.yaml b/a.yaml\nnew file mode 100644\n@@ -0,0 +1 @@\n+# Note.\n"
        self.assertRegex(classify(diff, None), "^code: ")

    def test_rename_is_code(self):
        diff = "diff --git a/a.yaml b/b.yaml\nsimilarity index 100%\nrename from a.yaml\nrename to b.yaml\n"
        self.assertRegex(classify(diff, None), "^code: ")


class ImageTest(unittest.TestCase):
    path = "src/__screenshots__/card.stories.ts/card-chromium-linux.png"

    def classify_commit(self, before, after):
        """Classify the change from the files `before` to the files `after` (path to bytes)."""
        with tempfile.TemporaryDirectory() as tmp:

            def git(*args):
                identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
                return subprocess.run(
                    ["git", "-C", tmp, *identity, *args], check=True, capture_output=True, encoding="utf-8"
                ).stdout

            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "root")
            for files in (before, after):
                git("rm", "-rq", "--ignore-unmatch", ".")
                for path, content in files.items():
                    file = pathlib.Path(tmp) / path
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(content)
                git("add", "-A")
                git("commit", "-q", "--allow-empty", "-m", "next")
            return classify(git("diff", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "HEAD~1", "HEAD"), None)

    def test_changed_added_and_deleted_images_are_no_code(self):
        old, new = b"\x89PNG\x00old", b"\x89PNG\x00new"
        for name, before, after in (
            ("changed", {self.path: old}, {self.path: new}),
            ("added", {}, {self.path: new}),
            ("deleted", {self.path: old}, {}),
        ):
            with self.subTest(name):
                self.assertEqual(self.classify_commit(before, after), "no-code")

    def test_image_with_a_code_change_is_code(self):
        before = {self.path: b"\x00old", "src/z.ts": b"const a = 1\n"}
        after = {self.path: b"\x00new", "src/z.ts": b"const a = 2\n"}
        self.assertRegex(self.classify_commit(before, after), "^code: src/z.ts")

    def test_svg_is_code(self):
        self.assertRegex(self.classify_commit({}, {"logo.svg": b"<svg/>\n"}), "^code: ")

    def test_other_binary_file_is_code(self):
        self.assertRegex(self.classify_commit({"a.wasm": b"\x00a"}, {"a.wasm": b"\x00b"}), "^code: ")

    def test_renamed_image_is_code(self):
        content = b"\x89PNG\x00" + b"x" * 200
        self.assertRegex(self.classify_commit({"a.png": content}, {"b.png": content}), "^code: ")


if __name__ == "__main__":
    unittest.main()
