# Confirming a removed test — `avera-waivers.json`

When a test passed before and is absent from the current run, `avera check` asks
for review: it cannot tell a deliberate removal from a lost test. A waivers file
is how a person says "removed on purpose, and here is why".

```bash
# 1. List the removed tests (creates the file or adds to it)
avera waivers --baseline main.xml --current pr.xml

# 2. Fill in reason and approved_by, commit the file

# 3. Check with it
avera check --baseline main.xml --current pr.xml --waivers avera-waivers.json
```

```json
{
  "schema_version": "avera.waivers.v0",
  "removed_tests": [
    {
      "test": "tests.test_iterutils.test_guiderator_size_bounds",
      "reason": "Checked an error text we no longer guarantee",
      "approved_by": "mikheil"
    }
  ]
}
```

In the GitHub Action (zero-config mode; the file must exist, an empty
`removed_tests` list is fine):

```yaml
      - uses: mikheil-galoian/avera@v1
        with:
          baseline: baseline.xml
          current: current.xml
          waivers: avera-waivers.json
```

`waivers` needs an AVERA release newer than 0.3.1. The full evidence pack
(`project_path`, `avera analyze`) does not support it yet and stops with exit code 2
in the Action.

## Rules

- **Only a disappearance can be confirmed.** A failure, a skipped test, a run with
  no results and a run in which nothing passed are treated as without the file.
- **One entry is one exact test**, with all its cases (`name[1]`, `name[2]`). There
  are no patterns.
- **No reason or no name, no effect.** Such entries are listed as a warning.
- **Everything is visible.** Confirmed removals are printed with reason and name;
  `--json` carries `waived_removed_tests`, `unused_waivers`, `incomplete_waivers`,
  `unverified_waivers` and `waivers_signatures_required`, and the evidence envelope records the SHA-256 of the file.
- **Delete used entries.** After the change is merged the entry matches nothing and
  AVERA warns about it. Left in place, it would confirm a later removal of a test
  with the same name.
- An unreadable or malformed file stops the check with exit code 2, also with
  `--report-only`.

## Signed waivers

Without a signature anyone who can change the file, an AI agent included, can
confirm a removal. With one, only the holder of a key can.

1. Create a key and keep it outside the repository: `openssl rand -hex 32`.
   Signatures are public, so AVERA refuses a key shorter than 32 characters.
   Use a separate key for each repository.
2. Store it as a repository secret, for example `AVERA_WAIVER_KEY`.
3. Require signatures in the Action:

   ```yaml
         - uses: mikheil-galoian/avera@v1
           env:
             AVERA_WAIVER_KEY: ${{ secrets.AVERA_WAIVER_KEY }}
           with:
             baseline: baseline.xml
             current: current.xml
             waivers: avera-waivers.json
             require_signed_waivers: 'true'
   ```

4. Read an entry, then sign it by name on your own machine, with the key in the
   environment. Do not give the key to an agent.

   ```bash
   avera sign-waivers --test tests.test_iterutils.test_guiderator_size_bounds
   ```

The signature (HMAC-SHA256) covers the test, the reason and `approved_by`.
Changing any of them, or moving the signature to another test, makes it invalid.
An entry that is unsigned or cannot be verified has no effect and is listed as a
warning, so the removal goes to review. That is also what happens when the key is
missing, for example in a pull request from a fork, which does not get secrets.
A change that removes no test is not affected.

A key in the environment turns the requirement on by itself. The explicit option
matters when the key is missing: without it an unsigned file would then be accepted.

## What it does not protect against

- **A changed workflow.** Whoever can change the workflow can drop the check, turn
  the requirement off or, from a branch in the same repository, print the secret.
  Protect it with [code owners](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)
  and turn on "Require review from Code Owners" for the main branch:

  ```text
  # .github/CODEOWNERS
  /.github/              @your-reviewer
  /avera-waivers.json    @your-reviewer
  ```

  A review stops the merge. It does not stop a workflow in a pushed branch from
  running, so give push access only to those who may know the key.
- **A shared key.** The signature proves that someone knew the key, not who it was.
  `approved_by` stays plain text.
- **An old signature.** A signed entry stays valid for that test. If the test comes
  back and is removed again, the old entry can be reused until the key is changed.

A renamed test counts as removed: AVERA does not guess that two names are the same
test, because a wrong guess would hide a lost one.
