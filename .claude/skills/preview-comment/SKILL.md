---
name: preview-comment
description: Draft the maintainer's short comment that tells an issue reporter a preview build of the fix is ready to try, with an optional link to its preview docs, for the maintainer to post. Use when the maintainer asks for the preview comment, or for a note that tells a reporter a preview build is ready.
---

# Preview comment

This skill drafts 1 comment for 1 issue. It tells the reporter that a preview build is ready, and it
can link the preview docs. The maintainer posts the comment. Never post a
comment on a GitHub issue.

## 1. Find the version and the docs

1. Find the open PR whose body has `Fixes #N` for the issue. If you find no PR or more than 1,
   ask the maintainer which PR.
2. Read the PR's comments. In the newest comment from `github-actions[bot]` with the marker
   `<!-- preview-release -->`, the first code span is the version, such as `0.29.0.dev422`.
3. If the PR has no such comment, tell the maintainer that the PR needs the `preview-release`
   label and a finished `publish` job. Do not guess a version.
4. In the newest comment with the marker `<!-- doc-preview-changed-pages -->`, take the
   `/docs/guide/` links. Skip "Release Notes". Choose the 1 page that matters most for the
   reporter.
5. If the PR's CHANGELOG bullet links to a section of the chosen page, add that `#anchor`.

## 2. Write the text

The text is in the maintainer's voice. Follow
[oss/owner-voice.md](https://github.com/prestomation/style-guides/blob/main/oss/owner-voice.md).

- 1 to 3 short sentences, about 40 words at most.
- Start with a quick thanks. Add "sorry about that" if something broke.
- Use contractions. No lists and no install steps.
- At most 1 docs link.
- Do not praise the request.

Use this template:

```text
Thanks for the {idea or report}! It's ready to try in preview build {version}. Let me know what you think.
```

Examples:

```text
Thanks for the report, sorry about that! It's fixed in preview build {version}.

Thanks for the idea! It's in preview build {version}, and the docs are here: {docs link}. Does that work for you?
```

## 3. Show the draft

Give the issue number and the PR. Then show the draft in a code block, so that the maintainer
can copy it.
