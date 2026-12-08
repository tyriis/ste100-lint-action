#!/usr/bin/env python3
"""GitHub Action entrypoint for ste-lint.

Reads INPUT_* environment variables, resolves file globs, runs the vendored
linter, emits GitHub workflow annotations, posts a sticky PR comment, and
exits 1 when hard violations exceed the baseline.

Inputs (environment):
    INPUT_PATHS     glob list, comma- or newline-separated (default: **/*.md)
    INPUT_BASELINE  tolerated hard violations (default: 0)
    INPUT_DISABLE   comma-separated rule names to silence
    INPUT_JSON      print the JSON report too (default: false)
    INPUT_COMMENT   post/update a sticky PR comment (default: true)

Comment posting needs:
    GITHUB_TOKEN        workflow token (automatic in Actions)
    GITHUB_REPOSITORY   owner/repo (automatic in Actions)
    INPUT_PR_NUMBER     pull request number (pass from the workflow)
"""
import glob
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request

WORKSPACE = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
MARKER = "<!-- ste-lint-report -->"
COMMENT_HEADER = "## ASD STE100 Lint"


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


def build_comment(files, findings, hard, advisory, words_total, baseline):
    rate = round(len(findings) * 100 / words_total, 1) if words_total else 0.0
    lines = [MARKER, COMMENT_HEADER, ""]

    if not findings:
        lines.append("> [!NOTE]")
        lines.append("> No violations found.")
    else:
        if hard:
            lines.append("> [!CAUTION]")
            lines.append(f"> {len(hard)} hard violations found. Fix them before merge.")
        if hard and advisory:
            # A true empty line (no ">") splits the blockquote so GitHub
            # renders two separate alerts instead of one merged box.
            lines.append("")
        if advisory:
            lines.append("> [!WARNING]")
            lines.append(f"> {len(advisory)} advisory findings. Review them; they do not fail the run.")

    lines.append("")
    lines.append(f"| Metric | Value |")
    lines.append(f"|---|---|")
    lines.append(f"| Files | {len(files)} |")
    lines.append(f"| Words | {words_total} |")
    lines.append(f"| Violations | {len(findings)} ({len(hard)} hard, {len(advisory)} advisory) |")
    lines.append(f"| Baseline | {baseline} |")
    lines.append(f"| Rate | {rate} per 100 words |")
    lines.append("")

    if findings:
        lines.append("### Findings")
        lines.append("")
        lines.append("| File | Line | Rule | Level | Match |")
        lines.append("|---|---|---|---|---|")
        for f in findings[:50]:  # cap to keep the comment readable
            level = "hard" if f["level"] == "advisory-free" else "advisory"
            lines.append(f"| {f['file']} | {f['line']} | {f['rule']} | {level} | `{f['match']}` |")
        if len(findings) > 50:
            lines.append("")
            lines.append(f"*{len(findings) - 50} more findings omitted.*")
        lines.append("")

    lines.append("*Hedges and modality (may, might, could) are never flagged: confidence is content.*")
    return "\n".join(lines)


def api_request(method, url, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"message": raw.decode(errors="replace")}


def post_sticky_comment(repo, pr_number, token, body):
    """Find the comment carrying MARKER and update it, or create a new one."""
    list_url = f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments?per_page=100"
    page = 1
    while True:
        status, comments = api_request("GET", f"{list_url}&page={page}", token)
        if status != 200:
            print(f"::warning::Could not list PR comments (HTTP {status}): "
                  f"{comments.get('message', 'unknown')}")
            return False
        for comment in comments:
            if MARKER in comment.get("body", ""):
                update_url = f"https://api.github.com/repos/{repo}/issues/comments/{comment['id']}"
                status, _ = api_request("PATCH", update_url, token, {"body": body})
                if status == 200:
                    print(f"Updated sticky comment {comment['id']} on PR #{pr_number}.")
                    return True
                print(f"::warning::Could not update comment {comment['id']} (HTTP {status}).")
                return False
        if not comments or len(comments) < 100:
            break
        page += 1

    create_url = f"https://api.github.com/repos/{repo}/issues/{pr_number}/comments"
    status, created = api_request("POST", create_url, token, {"body": body})
    if status == 201:
        print(f"Created sticky comment {created['id']} on PR #{pr_number}.")
        return True
    print(f"::warning::Could not create comment (HTTP {status}): "
          f"{created.get('message', 'unknown') if created else 'unknown'}")
    return False


def main():
    linter = load_linter()

    raw_paths = os.environ.get("INPUT_PATHS") or "**/*.md"
    patterns = raw_paths.replace("\n", ",").split(",")
    baseline = int(os.environ.get("INPUT_BASELINE") or 0)
    disable = {r for r in (os.environ.get("INPUT_DISABLE") or "").split(",") if r}
    as_json = (os.environ.get("INPUT_JSON") or "false").lower() == "true"
    want_comment = (os.environ.get("INPUT_COMMENT") or "true").lower() == "true"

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

    # sticky PR comment
    if want_comment:
        repo = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        # GitHub maps input names to INPUT_ env vars; read both underscore and
        # hyphen forms so a hyphenated input name cannot be silently dropped.
        pr_number = os.environ.get("INPUT_PR_NUMBER") or os.environ.get("INPUT_PR-NUMBER")
        missing = [name for name, val in (
            ("GITHUB_REPOSITORY", repo),
            ("GITHUB_TOKEN", token),
            ("INPUT_PR_NUMBER", pr_number),
        ) if not val]
        if missing:
            print(f"::warning::Comment skipped: missing {', '.join(missing)}.")
        else:
            body = build_comment(files, findings, hard, advisory, words_total, baseline)
            post_sticky_comment(repo, pr_number, token, body)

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
