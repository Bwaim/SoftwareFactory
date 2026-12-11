---
name: new-release
description: Release a new Software Factory version. Sets the version, merges a release PR, pushes the tag and waits for the GitHub release.
argument-hint: "[version]"
disable-model-invocation: true
---

# New release

A release is the tag `vX.Y.Z` on a merge commit of `main`. The tag push starts `.github/workflows/release.yml`. That workflow runs `scripts/build-release.sh X.Y.Z`. The script fails unless `X.Y.Z` is equal to the version in both version files:

- `software-factory/lib/factory/cli.py`: the line `VERSION = "X.Y.Z"`
- `software-factory/.claude-plugin/plugin.json`: the line `  "version": "X.Y.Z",`

Do all release work in a temporary worktree made from `origin/main`. The user's current folder, branch and files stay untouched for the whole run.

For version `X.Y.Z`, use these names:

- Branch: `release/vX.Y.Z`
- Tag: `vX.Y.Z`
- Commit message and PR title: `Release X.Y.Z`

## 1. Choose the version

1. Run `git fetch origin --tags`.
2. Find the latest tag with `git tag --list 'v*' --sort=-v:refname | head -1`.
3. List the commits with `git log --oneline <latest tag>..origin/main`. If the list is empty, stop and tell the user that there is nothing to release.
4. If the user gave a version, remove a leading `v`. If the user gave no version, propose the next patch version of the latest tag.
5. If `vX.Y.Z` exists locally or in `git ls-remote --tags origin vX.Y.Z`, stop and tell the user.
6. Show the version and the commit list. Ask the user to confirm the version, also when the user gave it.

Done when the user confirmed a version in the format `X.Y.Z`.

## 2. Check the local work

1. Run `git status --porcelain` and `git log --oneline origin/main..HEAD`.
2. If either output is not empty, show it. Ask: "These changes are not on origin/main and will not be in the release. Continue?"
3. If the user answers no, stop.

## 3. Prepare the release branch

1. Run `dir="$(mktemp -d)/release"` and `git worktree add -b release/vX.Y.Z "$dir" origin/main`.
2. In `$dir`, set the version in the two version files.
3. In `$dir`, run `sh scripts/build-release.sh X.Y.Z "$(mktemp -d)"`. It must exit with 0.
4. Make sure that `git -C "$dir" diff --stat` shows only the two version files, with one changed line each.
5. Commit with the message `Release X.Y.Z` and no other lines.
6. Run `git -C "$dir" push -u origin release/vX.Y.Z`.

If a step before the push fails, remove the worktree and the local branch, then report the error.

## 4. Open and merge the PR

1. Get the PRs merged since the latest tag from `git log --merges --format='%s%n%b' <latest tag>..origin/main`.
2. Run `gh pr create --base main --head release/vX.Y.Z --title "Release X.Y.Z"`. Use this body:
   - `Sets the version to X.Y.Z in cli.py and plugin.json.`
   - `Includes:`, then one line `#N: <PR title>` for each merged PR.
3. Run `gh pr merge <number> --merge`.
4. Run `gh pr view <number> --json state,mergeCommit`.

Done when the state is `MERGED` and `mergeCommit.oid` has a value.

## 5. Clean up and push the tag

1. Run `git worktree remove "$dir"` and `git branch -D release/vX.Y.Z`.
2. Run `git fetch origin`.
3. Run `git tag vX.Y.Z <mergeCommit.oid>`. Make a lightweight tag, with no `-a` and no message.
4. Run `git push origin vX.Y.Z`.

## 6. Watch the release

1. Find the run with `gh run list --workflow release.yml --branch vX.Y.Z --limit 1 --json databaseId`. If the list is empty, wait a few seconds and try again.
2. Run `gh run watch <databaseId> --exit-status`.
3. If the run fails, show `gh run view <databaseId> --log-failed` and stop.
4. Run `gh release view vX.Y.Z --json url,assets`.

Done when the assets include `software-factory.tar.gz`. Tell the user: "Release vX.Y.Z is ready: <url>".

## Failures after the push

If a step fails after the push in step 3, stop. Report the step and the error. Keep the pushed branch, the PR, the merge and the tag as they are. The user decides the fix.
