import ast
import json
import os
import sys


def complexity(node):
    branches = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.IfExp,
        ast.Assert,
        ast.Match,
        ast.Try,
        ast.ExceptHandler,
        ast.With,
        ast.AsyncWith,
    )
    score = 1 + sum(isinstance(child, branches) for child in ast.walk(node))
    score += sum(len(child.values) - 1 for child in ast.walk(node) if isinstance(child, ast.BoolOp))
    return score


def main():
    raw = sys.stdin.read() or os.environ.get("DEVSTUDIO_SKILL_INPUT", "{}")
    inputs = json.loads(raw)
    code = inputs.get("code", "")
    threshold = inputs.get("complexity_threshold", 10)
    lines = code.splitlines()
    functions = []
    risk_flags = []
    try:
        tree = ast.parse(code or "\n")
    except SyntaxError as exc:
        tree = ast.parse("\n")
        risk_flags.append(f"syntax_error:{exc.lineno or 0}:{exc.msg}")

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        start = getattr(node, "lineno", 0)
        end = getattr(node, "end_lineno", start)
        score = complexity(node)
        name = getattr(node, "name", "<lambda>")
        functions.append(
            {
                "name": name,
                "line_start": start,
                "line_end": end,
                "line_count": end - start + 1,
                "complexity": score,
            }
        )
        if score >= threshold:
            risk_flags.append(f"high_complexity:{name}:{score}")
        if end - start + 1 > 50:
            risk_flags.append(f"long_function:{name}:{end - start + 1}")

    functions.sort(key=lambda item: (item["line_start"], item["name"]))
    output = {
        "line_count": len(lines),
        "non_empty_line_count": sum(bool(line.strip()) for line in lines),
        "function_count": len(functions),
        "max_complexity": max((item["complexity"] for item in functions), default=0),
        "functions": functions,
        "risk_flags": risk_flags,
    }
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
