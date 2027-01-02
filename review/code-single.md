<!--
Adapted from the `code-review` command of anthropics/claude-plugins-official
(plugins/code-review/commands/code-review.md), Copyright Anthropic, Apache
License 2.0. Changes: the review covers the scope the workflow chose (the whole
pull request, or only the commits pushed since the last review); the
eligibility check is done by the workflow before this runs; Claude's earlier
findings are read from a file the workflow writes, because `gh pr view
--comments` does not list inline review comments; a review without issues posts
no comment, and every review ends with a structured result that the workflow
checks; the session reviews alone, because this file serves pull requests that
change only comments or images, and callers that chose `review-profile: single`.
-->

Provide a code review for a pull request. The workflow has written everything
you need to know about this run to `.review-kit/run/context.md`: read it first.
It gives the pull request URL, the scope of this review, and the paths of the
files described below.

**Scope.** When the scope is `full`, review every change in the pull request
(the pull request diff file). When it is `increment`, review only the changes in the
increment diff file: the commits pushed since Claude last reviewed this pull
request. Read the whole pull request diff for context, but flag only problems
that the increment introduces or makes wrong. Earlier commits were reviewed
already.

**Earlier findings.** The previous-findings file lists what Claude already
reported on this pull request. Do not report any of them again, and do not
contradict them. If the increment fixes one, say nothing about it.

Review the changes yourself, without subagents:

1. Read the CLAUDE.md files that apply: the root one and any in a directory that contains a file changed in scope, or in one of its parents. A CLAUDE.md applies only to files under its directory.
2. Read the changes in scope and the code around them. Look for:
   - code that does the wrong thing: report the concrete scenario (an input, or a state that can occur in production) and the code path that leads there;
   - code that fails to compile or parse;
   - a comment that states something the code does not do;
   - a violation of a CLAUDE.md rule you can quote.
3. Follow each candidate through the code before you keep it, and drop it when the code already handles it.

Do not report style, subjective suggestions, anything a linter catches, general quality concerns no CLAUDE.md rule covers, a rule the code silences with an ignore comment, problems outside the scope, or anything in the previous-findings file.

4. Post one inline comment per issue with `mcp__github_inline_comment__create_inline_comment` and `confirmed: true`: a brief description, the evidence with a link, and a suggestion block only when committing it fixes the issue entirely. Link to files with the full commit sha and a line range, e.g. `https://github.com/<owner>/<repo>/blob/<full sha>/<path>#L4-L7`. When there are no issues, post nothing.
5. End the run by returning the structured result: `review_agents_launched` is 0, `inline_comments_posted` is the number of inline comments you posted, and `summary` lists the issues, or says "No issues found. Checked for bugs and CLAUDE.md compliance." For an `increment` review, name the commits covered, as given in the context file. The workflow checks the number of inline comments against the pull request and fails the review when it does not match.

Use gh CLI to interact with GitHub. Do not use web fetch. Never post a summary or conversation comment (`gh pr comment`): the findings are the inline comments, and the result goes to the workflow.
