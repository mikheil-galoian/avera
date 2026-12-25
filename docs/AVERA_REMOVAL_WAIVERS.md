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
  `--json` carries `waived_removed_tests`, `unused_waivers` and
  `incomplete_waivers`, and the evidence envelope records the SHA-256 of the file.
- **Delete used entries.** After the change is merged the entry matches nothing and
  AVERA warns about it. Left in place, it would confirm a later removal of a test
  with the same name.
- An unreadable or malformed file stops the check with exit code 2, also with
  `--report-only`.

## What it does not protect against

Whoever can change the file can confirm a removal, including the author of the
change and an AI agent. `approved_by` is text, not proof. Require a review by a
named person with [code owners](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners):

```text
# .github/CODEOWNERS
/avera-waivers.json    @your-reviewer
/.github/CODEOWNERS    @your-reviewer
```

and turn on "Require review from Code Owners" for the main branch. Without that
rule the file only makes a removal explicit, it does not control it.

A renamed test counts as removed: AVERA does not guess that two names are the same
test, because a wrong guess would hide a lost one.
