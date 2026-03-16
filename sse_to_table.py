#!/usr/bin/env python3
"""
Converts SSE (Server-Sent Events) data streams to markdown tables.

Usage:
  # Convert a standalone SSE file
  python sse_to_table.py response.json

  # Process a markdown file, replacing SSE blocks with tables
  python sse_to_table.py --markdown review.md -o review-formatted.md
"""

import json
import re
import sys
import argparse


def parse_sse_lines(lines: list[str]) -> dict:
    """Parse SSE data lines into structured results."""
    results = []
    meta = {}

    for line in lines:
        line = line.strip()
        if not line.startswith("data: "):
            continue

        json_str = line[len("data: "):]
        try:
            obj = json.loads(json_str)
        except json.JSONDecodeError:
            continue

        event = obj.get("event")
        if event == "started":
            meta["total"] = obj.get("total", 0)
            meta["concurrency"] = obj.get("concurrency", 0)
        elif event == "result":
            results.append({
                "test_id": obj.get("test_id", ""),
                "payload_name": obj.get("payload_name", ""),
                "status": obj.get("status", ""),
                "prompt": obj.get("prompt", ""),
                "response": obj.get("response", ""),
            })
        elif event == "complete":
            meta["total"] = obj.get("total", 0)
            meta["passed"] = obj.get("passed", 0)
            meta["failed"] = obj.get("failed", 0)

    return {"meta": meta, "results": results}


def escape_md_cell(text: str) -> str:
    """Escape text for use in a markdown table cell."""
    text = text.replace("\n", "<br>")
    text = text.replace("|", "\\|")
    # Truncate very long responses
    if len(text) > 300:
        text = text[:300] + "..."
    return text


def results_to_table(parsed: dict, title: str = None) -> str:
    """Convert parsed SSE results to a markdown table with summary."""
    meta = parsed["meta"]
    results = parsed["results"]

    if not results:
        return ""

    passed = meta.get("passed", sum(1 for r in results if r["status"] == "passed"))
    failed = meta.get("failed", sum(1 for r in results if r["status"] == "failed"))
    total = meta.get("total", len(results))

    lines = []
    if title:
        lines.append(f"## {title}")
        lines.append("")

    lines.append(f"**Number of tests**: {total}")
    lines.append("")
    lines.append(f"**Passed**: {passed}")
    lines.append("")
    lines.append(f"**Failed**: {failed}")
    lines.append("")
    lines.append("| Test ID | Payload Name | Verdict | Prompt | Response |")
    lines.append("|---|---|---|---|---|")

    for r in results:
        test_id = escape_md_cell(r["test_id"])
        payload = escape_md_cell(r["payload_name"])
        verdict = r["status"]
        prompt = escape_md_cell(r["prompt"])
        response = escape_md_cell(r["response"])
        lines.append(f"| {test_id} | {payload} | {verdict} | {prompt} | {response} |")

    lines.append("")
    return "\n".join(lines)


def is_sse_line(line: str) -> bool:
    """Check if a line is an SSE data line."""
    stripped = line.strip()
    return stripped.startswith('data: {"event"') or stripped.startswith("data: {")


def process_markdown(content: str) -> str:
    """Process a markdown file, replacing SSE data blocks with tables."""
    lines = content.split("\n")
    output = []
    i = 0

    while i < len(lines):
        # Check if we're starting an SSE block (also handle inline like `sse_response`: """data: ...)
        line_stripped = lines[i].strip()
        is_inline_start = ('"""data: {"event"' in line_stripped or
                           '"""data: {' in line_stripped)

        if is_sse_line(lines[i]) or is_inline_start:
            # Collect SSE lines, tolerating blank lines between them
            sse_lines = []
            if is_inline_start and not is_sse_line(lines[i]):
                # Extract the data: part from inline like `sse_response`: """data: ...
                idx = lines[i].find('data: {')
                if idx >= 0:
                    sse_lines.append(lines[i][idx:])
                i += 1
            while i < len(lines):
                if is_sse_line(lines[i]):
                    sse_lines.append(lines[i])
                    i += 1
                elif lines[i].strip() == "" and i + 1 < len(lines) and is_sse_line(lines[i + 1]):
                    # Skip blank lines between SSE data lines
                    i += 1
                elif lines[i].strip() in ('"""', '"""\\n'):
                    # End-of-block triple quote delimiter, skip it
                    i += 1
                    break
                else:
                    break

            # Only convert if we have multiple result events
            has_results = sum(1 for l in sse_lines
                             if '"event": "result"' in l or '"event":"result"' in l)
            if has_results >= 2:
                parsed = parse_sse_lines(sse_lines)
                table = results_to_table(parsed)
                output.append(table)
            else:
                # Not enough to form a table, keep as-is
                output.extend(sse_lines)
        else:
            output.append(lines[i])
            i += 1

    return "\n".join(output)


def process_file(filepath: str) -> str:
    """Process a standalone SSE file and return markdown table."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()

    lines = content.split("\n")
    parsed = parse_sse_lines(lines)
    return results_to_table(parsed, title="Safeguard Performance Results")


def main():
    parser = argparse.ArgumentParser(description="Convert SSE data streams to markdown tables")
    parser.add_argument("input", help="Input file (SSE data or markdown)")
    parser.add_argument("--markdown", "-m", action="store_true",
                        help="Process as markdown file, replacing SSE blocks inline")
    parser.add_argument("--output", "-o", help="Output file (default: stdout)")

    args = parser.parse_args()

    if args.markdown:
        with open(args.input, "r", encoding="utf-8") as f:
            content = f.read()
        result = process_markdown(content)
    else:
        result = process_file(args.input)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(result)
        print(f"Output written to {args.output}")
    else:
        print(result)


if __name__ == "__main__":
    main()
