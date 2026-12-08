#!/usr/bin/env python3
"""GitHub Action entrypoint for ste-lint.

Reads INPUT_* environment variables, resolves file globs, runs the vendored
linter, emits GitHub workflow annotations, and exits 1 when hard violations
exceed the baseline.

Inputs (environment):
    INPUT_PATHS     glob list, comma- or newline-separated (default: **/*.md)
    INPUT_BASELINE  tolerated hard violations (default: 0)
    INPUT_DISABLE   comma-separated rule names to silence
    INPUT_JSON      print the JSON report too (default: false)
"""
import glob
import importlib.util
import json
import os
import sys

WORKSPACE = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()


def load_linter():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ste-lint.py")
    spec = importlib.util.spec_from_file_location("ste_lint", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load linter at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve_paths(patterns):
    files = []
    for pattern in patterns:
        pattern = pattern.strip()
        if not pattern:
            continue
        matches = glob.glob(os.path.join(WORKSPACE, pattern), recursive=True)
        files.extend(sorted(m for m in matches if os.path.isfile(m)))
    # dedupe, keep order
    seen = set()
    unique = []
    for f in files:
        if f not in seen:
            seen.add(f)
            unique.append(f)
    return unique


def main():
    linter = load_linter()

    raw_paths = os.environ.get("INPUT_PATHS") or "**/*.md"
    patterns = raw_paths.replace("\n", ",").split(",")
    baseline = int(os.environ.get("INPUT_BASELINE") or 0)
    disable = {r for r in (os.environ.get("INPUT_DISABLE") or "").split(",") if r}
    as_json = (os.environ.get("INPUT_JSON") or "false").lower() == "true"

    files = resolve_paths(patterns)
    if not files:
        print(f"No files matched: {raw_paths}")
        return 0

    findings = []
    words_total = 0
    for path in files:
        rel = os.path.relpath(path, WORKSPACE)
        with open(path, encoding="utf-8") as handle:
            f, w = linter.lint(handle.read(), filename=rel)
        findings.extend(f)
        words_total += w

    findings = [f for f in findings if f["rule"] not in disable]
    hard = [f for f in findings if f["level"] == "advisory-free"]
    advisory = [f for f in findings if f["level"] != "advisory-free"]

    # GitHub workflow commands -> PR annotations
    for f in findings:
        cmd = "error" if f["level"] == "advisory-free" else "warning"
        # escape workflow-command special chars in the message
        message = f["message"].replace("::", ":_:").replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{cmd} file={f['file']},line={f['line']},col={f['col']}::{f['rule']}: {message}")

    # step summary
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        rate = round(len(findings) * 100 / words_total, 1) if words_total else 0.0
        lines = [
            "## ste-lint",
            "",
            f"- Files: {len(files)}",
            f"- Words: {words_total}",
            f"- Violations: {len(findings)} ({len(hard)} hard, {len(advisory)} advisory)",
            f"- Baseline: {baseline}",
            f"- Rate: {rate} per 100 words",
        ]
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    if as_json:
        print(json.dumps({"violations": findings, "count": len(findings),
                          "hard_count": len(hard), "baseline": baseline,
                          "words": words_total}, indent=2))

    print(f"\n{len(findings)} violations ({len(hard)} hard, baseline {baseline}), "
          f"{words_total} words")
    print("Hedges/modality (may, might, could) are never flagged: confidence is content.")

    return 1 if len(hard) > baseline else 0


if __name__ == "__main__":
    sys.exit(main())