# Folio 0.1.1 promotion procedure

This procedure is for a later, explicitly authorized promotion. The current
candidate remains local on `dev/ubuntu-deb`; it does not publish or change
`main` by itself.

## Before promotion

1. Complete the release blockers in `README.md` in this directory. Confirm the
   exact candidate commit is clean and the `.deb` was built reproducibly from
   that commit. Keep the candidate commit, package, checksum, release notes,
   and test record together.
2. Fetch references and record the graph before changing branches:

   ```bash
   git fetch origin --prune
   git status --short --branch
   git log --graph --decorate --oneline --all -40
   git merge-base --is-ancestor origin/main dev/ubuntu-deb
   git rev-list --left-right --count origin/main...dev/ubuntu-deb
   ```

3. Confirm `main` is an ancestor of the candidate. If it is not, stop and
   inspect the divergence; do not rebase or rewrite either history as part of
   a release promotion.

## Promote the candidate

With authorization to change the branch, update local `main` by fast-forward.
This checkout currently has no local `main` branch, so create it from the
fetched remote tracking branch first:

```bash
git switch --track -c main origin/main
```

If a local `main` branch exists when the procedure is run, use `git switch
main` instead. Then run:

```bash
git pull --ff-only origin main
git merge --ff-only dev/ubuntu-deb
git log -1 --format='%H %s'
git push origin main
```

If the remote `main` advanced after the inspection, the push must fail rather
than rewrite it. Fetch and repeat the graph review before continuing. Keep
feature work on topic branches from `main`; bug fixes should first land on
`main`, then be merged or cherry-picked into any active feature branch. Avoid
making experimental editor work a prerequisite for stable fixes.

## Tag and publish

After the promoted `main` commit matches the qualified candidate, create the
release tag and publish the prepared assets only when separately authorized:

```bash
git tag -a v0.1.1 -m 'Folio 0.1.1'
git push origin v0.1.1
```

Attach `folio_0.1.1_all.deb`, its generated `.sha256` file, and
`RELEASE_NOTES_0.1.1.md` to a GitHub Release for `v0.1.1`. Verify the uploaded
package hash against the checksum file. State that the package targets Ubuntu
26.04 LTS amd64 and list any incomplete verification plainly. Do not describe
Cloudflare Pages or D1 as qualified unless those services passed their
separate real-resource checks.

## Rollback

Before pushing, a local fast-forward can be undone by returning local `main`
to its recorded pre-promotion commit. After pushing or publishing a tag, keep
history intact: make a corrective commit or revert the release changes on
`main`, publish a new version, and mark a withdrawn release asset as superseded
instead of silently replacing it. Do not force-push or move a public tag.
