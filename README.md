# ste-lint-action

Lint markdown files against the structural rules of ASD-STE100
(Simplified Technical English). The linter is a single Python file
with no dependencies. It flags semicolons, soft phrasal verbs,
marketing adjectives, nominalizations, long sentences, synonym
rotation, and dangling conjunctions. Advisory findings (passive
voice, compound tenses) print as warnings and never fail the run.
Hedges and modality are never flagged: confidence is content.

## Usage

```yaml
jobs:
  ste-lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: tyriis/ste100-lint-action@v1
```

Lint specific paths, tolerate a baseline, or silence rules:

```yaml
      - uses: tyriis/ste100-lint-action@v1
        with:
          paths: docs/**/*.md,README.md
          baseline: 5
          disable: synonym-rotation
          json: true
```

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `paths` | `**/*.md` | Glob patterns, comma- or newline-separated |
| `baseline` | `0` | Hard violations tolerated before the run fails |
| `disable` | (empty) | Comma-separated rule names to silence |
| `json` | `false` | Print the JSON report to the log |

## Output

Hard violations appear as PR annotations (error level). Advisory
findings appear as warnings. A step summary reports file, word, and
violation counts. The action exits 1 when hard violations exceed the
baseline.

## Rules

| Rule | Level |
|---|---|
| semicolon | hard |
| phrasal-verb | hard |
| marketing-adjective | hard |
| nominalization | hard |
| long-sentence | hard |
| synonym-rotation | hard |
| dangling-conjunction | hard |
| passive-voice | advisory |
| present-perfect | advisory |

## Provenance

`ste-lint.py` is a vendored copy of the linter from the asd-ste100
Hermes skill. The skill is the source of truth. Update the copy by
running the skill script against this file and diffing.