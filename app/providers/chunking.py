from __future__ import annotations

import ast
import base64
import gzip
import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tiktoken


# OpenAI cl100k_base ranks and pattern from tiktoken_ext.openai_public.
# The pinned table is packaged so even an empty cache never needs a network request.
def _load_encoding() -> tiktoken.Encoding:
    data = gzip.decompress(Path(__file__).with_name("data").joinpath("cl100k_base.tiktoken.gz").read_bytes())
    if hashlib.sha256(data).hexdigest() != "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7":
        raise RuntimeError("Invalid bundled cl100k_base vocabulary")
    ranks = {base64.b64decode(token): int(rank) for token, rank in (line.split() for line in data.splitlines())}
    return tiktoken.Encoding(
        name="cl100k_base",
        pat_str="'(?i:[sdmt]|ll|ve|re)|[^\\r\\n\\p{L}\\p{N}]?+\\p{L}++|\\p{N}{1,3}+| ?[^\\s\\p{L}\\p{N}]++[\\r\\n]*+|\\s++$|\\s*[\\r\\n]|\\s+(?!\\S)|\\s",
        mergeable_ranks=ranks,
        special_tokens={},
    )


_ENCODING = _load_encoding()


@dataclass
class ChunkSpec:
    chunk_index: int
    content: str
    parent_context: str
    token_count: int
    metadata: dict[str, Any] = field(default_factory=dict)


def count_tokens(text: str) -> int:
    return len(_ENCODING.encode_ordinary(text))


def detect_doc_type(source_path: str, explicit_type: str | None = None) -> str:
    if explicit_type:
        normalized = explicit_type.lower().strip()
        aliases = {
            "md": "markdown",
            "py": "python",
            "ts": "typescript",
            "tsx": "typescript",
            "js": "typescript",
            "jsx": "typescript",
            "txt": "text",
        }
        normalized = aliases.get(normalized, normalized)
        if normalized in {"markdown", "python", "java", "typescript", "text"}:
            return normalized
    suffix = Path(source_path).suffix.lower()
    if suffix in {".md", ".markdown"}:
        return "markdown"
    if suffix == ".py":
        return "python"
    if suffix == ".java":
        return "java"
    if suffix in {".ts", ".tsx", ".js", ".jsx"}:
        return "typescript"
    return "text"


def chunk_document(
    content: str,
    source_path: str,
    doc_type: str | None = None,
    max_tokens: int = 380,
    overlap_tokens: int = 60,
) -> list[ChunkSpec]:
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if overlap_tokens < 0 or overlap_tokens >= max_tokens:
        raise ValueError("overlap_tokens must be non-negative and smaller than max_tokens")
    if not content or not content.strip():
        return []

    resolved_type = detect_doc_type(source_path, doc_type)
    if resolved_type == "markdown":
        segments = _markdown_segments(content, source_path)
    elif resolved_type == "python":
        segments = _python_segments(content, source_path)
    elif resolved_type in {"java", "typescript"}:
        segments = _c_like_segments(content, source_path, resolved_type)
    else:
        segments = _text_segments(content, source_path)
    return _materialize_segments(
        segments,
        source_path=source_path,
        doc_type=resolved_type,
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
    )


def _segment(
    content: str,
    parent_context: str,
    chunk_strategy: str,
    **metadata: Any,
) -> dict[str, Any]:
    return {
        "content": content.strip(),
        "parent_context": parent_context.strip(),
        "metadata": {"chunk_strategy": chunk_strategy, **metadata},
    }


def _materialize_segments(
    segments: list[dict[str, Any]],
    source_path: str,
    doc_type: str,
    max_tokens: int,
    overlap_tokens: int,
) -> list[ChunkSpec]:
    chunks: list[ChunkSpec] = []
    for parent_index, segment in enumerate(segments):
        content = segment["content"]
        if not content:
            continue
        tokens = _ENCODING.encode_ordinary(content)
        windows: list[tuple[int, int]] = []
        if len(tokens) <= max_tokens:
            windows.append((0, len(tokens)))
        else:
            stride = max_tokens - overlap_tokens
            start = 0
            while start < len(tokens):
                end = min(start + max_tokens, len(tokens))
                windows.append((start, end))
                if end == len(tokens):
                    break
                start += stride

        for child_index, (start, end) in enumerate(windows):
            child_content = _ENCODING.decode(tokens[start:end])
            metadata = {
                **segment["metadata"],
                "doc_type": doc_type,
                "source_path": source_path,
                "parent_index": parent_index,
                "child_index": child_index,
                "child_count": len(windows),
            }
            if doc_type == "text" and child_index > 0:
                metadata["semantic_boundary"] = False
            chunks.append(
                ChunkSpec(
                    chunk_index=len(chunks),
                    content=child_content,
                    parent_context=segment["parent_context"],
                    token_count=end - start,
                    metadata=metadata,
                )
            )
    return chunks


def _markdown_segments(content: str, source_path: str) -> list[dict[str, Any]]:
    lines = content.splitlines()
    sections: list[tuple[list[str], list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    current_headings: list[str] = []
    current_lines: list[str] = []
    in_fence = False

    def flush() -> None:
        nonlocal current_lines, current_headings
        if any(line.strip() for line in current_lines):
            sections.append((current_headings, current_lines))
        current_lines = []
        current_headings = []

    for line in lines:
        if re.match(r"^\s*(```|~~~)", line):
            in_fence = not in_fence
        heading = None if in_fence else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            flush()
            level = len(heading.group(1))
            title = heading.group(2).strip()
            heading_stack = [(n, text) for n, text in heading_stack if n < level]
            heading_stack.append((level, title))
            current_headings = [text for _, text in heading_stack]
        current_lines.append(line)
    flush()

    segments = []
    for headings, section_lines in sections:
        path = " > ".join(headings)
        body = section_lines[1:] if headings and section_lines else section_lines
        intro = _section_intro(body)
        if path:
            parent = f"Heading path: {path}"
            if intro:
                parent += f"\nSection intro: {intro}"
        else:
            parent = f"Document: {Path(source_path).name}"
            if intro:
                parent += f"\nSection intro: {intro}"
        segments.append(
            _segment(
                "\n".join(section_lines),
                parent,
                "markdown_headings",
                heading_path=path,
                heading_level=len(re.match(r"^(#{1,6})", section_lines[0]).group(1)) if headings else 0,
            )
        )
    return segments


def _section_intro(lines: list[str]) -> str:
    paragraph: list[str] = []
    for line in lines:
        if not line.strip():
            if paragraph:
                break
            continue
        if re.match(r"^#{1,6}\s+", line):
            continue
        paragraph.append(line.strip())
        if len(" ".join(paragraph)) >= 400:
            break
    return " ".join(paragraph)[:500]


def _python_segments(content: str, source_path: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return [
            _segment(
                content,
                f"Module: {Path(source_path).name}\nPython source could not be parsed; using text fallback.",
                "python_syntax_fallback",
                symbol_name=Path(source_path).stem,
                symbol_type="module",
                class_name="",
            )
        ]

    lines = content.splitlines(keepends=True)
    module_doc = ast.get_docstring(tree, clean=False) or ""
    module_context = f"Module: {Path(source_path).name}"
    if module_doc:
        module_context += f"\nModule docstring:\n{module_doc}"

    def node_bounds(node: ast.AST) -> tuple[int, int]:
        start = getattr(node, "lineno", 1)
        decorators = getattr(node, "decorator_list", [])
        if decorators:
            start = min(start, min(d.lineno for d in decorators))
        return start, getattr(node, "end_lineno", start)

    def node_text(node: ast.AST) -> str:
        start, end = node_bounds(node)
        return "".join(lines[start - 1 : end])

    def without_nodes(text: str, nodes: list[ast.AST], offset: int = 1) -> str:
        text_lines = text.splitlines(keepends=True)
        excluded: set[int] = set()
        for node in nodes:
            start, end = node_bounds(node)
            for lineno in range(start - offset + 1, end - offset + 2):
                if lineno >= 1:
                    excluded.add(lineno)
        return "".join(line for index, line in enumerate(text_lines, 1) if index not in excluded)

    segments: list[dict[str, Any]] = []
    definitions = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    module_shell = without_nodes(content, definitions).strip()
    if module_shell:
        segments.append(
            _segment(
                module_shell,
                module_context,
                "python_ast",
                symbol_name=Path(source_path).stem,
                symbol_type="module",
                class_name="",
            )
        )

    for node in definitions:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbol_type = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            segments.append(
                _segment(
                    node_text(node),
                    module_context,
                    "python_ast",
                    symbol_name=node.name,
                    symbol_type=symbol_type,
                    class_name="",
                )
            )
            continue

        class_doc = ast.get_docstring(node, clean=False) or ""
        class_header = lines[node.lineno - 1].strip()
        class_context = f"{module_context}\nClass: {class_header}"
        if class_doc:
            class_context += f"\nClass docstring:\n{class_doc}"
        methods = [
            child
            for child in node.body
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ]
        class_shell = without_nodes(node_text(node), methods, offset=node_bounds(node)[0])
        if class_shell.strip():
            segments.append(
                _segment(
                    class_shell,
                    class_context,
                    "python_ast",
                    symbol_name=node.name,
                    symbol_type="class",
                    class_name=node.name,
                )
            )
        for method in methods:
            if isinstance(method, ast.ClassDef):
                continue
            symbol_type = "async_method" if isinstance(method, ast.AsyncFunctionDef) else "method"
            segments.append(
                _segment(
                    node_text(method),
                    class_context,
                    "python_ast",
                    symbol_name=method.name,
                    symbol_type=symbol_type,
                    class_name=node.name,
                )
            )

    if not segments:
        segments.append(
            _segment(
                content,
                module_context,
                "python_ast",
                symbol_name=Path(source_path).stem,
                symbol_type="module",
                class_name="",
            )
        )
    return segments


_JAVA_TYPE_RE = re.compile(
    r"(?m)^[ \t]*(?:(?:public|protected|private|abstract|final|static|strictfp|sealed)\s+)*"
    r"(class|interface|enum|record)\s+([A-Za-z_$][\w$]*)[^\n{]*\{"
)
_TS_TYPE_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?"
    r"(class|interface|enum)\s+([A-Za-z_$][\w$]*)[^\n{]*\{"
)
_JAVA_METHOD_RE = re.compile(
    r"(?m)^[ \t]*(?:@[\w.]+(?:\([^)]*\))?\s*)*"
    r"(?:(?:public|protected|private|static|final|synchronized|abstract|native|default|strictfp)\s+)*"
    r"(?:<[^>{}]+>\s*)?(?:[\w$<>\[\],.?]+\s+)?"
    r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[^\n{]+)?\{"
)
_TS_METHOD_RE = re.compile(
    r"(?m)^[ \t]*(?:(?:public|private|protected|static|async|readonly|abstract|override|get|set)\s+)*"
    r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?::\s*[^\n{]+)?\{"
)
_TS_FUNCTION_RE = re.compile(
    r"(?m)^[ \t]*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+"
    r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)[^\n{]*\{"
)
_TS_ARROW_RE = re.compile(
    r"(?m)^[ \t]*(export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)[^=\n]*=\s*"
    r"(?:async\s*)?(?:\([^;{}]*\)|[A-Za-z_$][\w$]*)\s*=>\s*\{"
)


def _c_like_segments(content: str, source_path: str, language: str) -> list[dict[str, Any]]:
    type_re = _JAVA_TYPE_RE if language == "java" else _TS_TYPE_RE
    method_re = _JAVA_METHOD_RE if language == "java" else _TS_METHOD_RE
    type_matches = list(type_re.finditer(content))
    type_blocks: list[tuple[re.Match[str], int]] = []
    for match in type_matches:
        open_brace = content.find("{", match.start(), match.end())
        close_brace = _matching_brace(content, open_brace)
        if close_brace is not None:
            type_blocks.append((match, close_brace))

    outer_blocks: list[tuple[re.Match[str], int]] = []
    for match, close in type_blocks:
        if any(other.start() < match.start() and match.end() <= close_other for other, close_other in type_blocks if other is not match):
            continue
        outer_blocks.append((match, close))
    if not outer_blocks and type_blocks:
        outer_blocks = [type_blocks[0]]

    declaration_starts = [match.start() for match, _ in type_blocks]
    if language == "typescript":
        declaration_starts += [match.start() for match in _TS_FUNCTION_RE.finditer(content)]
        declaration_starts += [match.start() for match in _TS_ARROW_RE.finditer(content)]
    first_declaration = min(declaration_starts) if declaration_starts else 0
    file_header = content[:first_declaration].strip()
    file_context = f"File: {Path(source_path).name}"
    if file_header:
        file_context += f"\nFile header:\n{file_header[:1200]}"
    strategy = "java_declarations" if language == "java" else "typescript_declarations"
    segments: list[dict[str, Any]] = []

    for match, close in outer_blocks:
        declaration_type, symbol_name = match.group(1), match.group(2)
        open_brace = content.find("{", match.start(), match.end())
        declaration_header = content[match.start() : open_brace + 1].strip()
        context = f"{file_context}\nEnclosing declaration:\n{declaration_header}"
        body = content[open_brace + 1 : close]
        methods: list[tuple[re.Match[str], int, int]] = []
        for method_match in method_re.finditer(body):
            if method_match.group(1) in {"if", "for", "while", "switch", "catch", "return", "new"}:
                continue
            if _brace_depth(body, method_match.start()) != 0:
                continue
            method_open = body.find("{", method_match.start(), method_match.end())
            method_close = _matching_brace(body, method_open)
            if method_close is not None:
                methods.append((method_match, method_open, method_close))

        full_declaration = content[match.start() : close + 1]
        shell = full_declaration
        for method_match, method_open, method_close in reversed(methods):
            relative_start = method_match.start() + open_brace + 1 - match.start()
            relative_end = method_close + open_brace + 2 - match.start()
            shell = shell[:relative_start] + "\n" + shell[relative_end:]
        segments.append(
            _segment(
                shell,
                context,
                strategy,
                symbol_name=symbol_name,
                declaration_type=declaration_type,
            )
        )
        for method_match, method_open, method_close in methods:
            method_content = body[method_match.start() : method_close + 1]
            segments.append(
                _segment(
                    method_content,
                    context,
                    strategy,
                    symbol_name=method_match.group(1),
                    declaration_type="method",
                    class_name=symbol_name,
                )
            )

    if language == "typescript":
        occupied = [(match.start(), close + 1) for match, close in outer_blocks]
        for pattern, declaration_type in ((_TS_FUNCTION_RE, "function"), (_TS_ARROW_RE, "export_function")):
            for match in pattern.finditer(content):
                if any(start <= match.start() < end for start, end in occupied):
                    continue
                if declaration_type == "export_function":
                    symbol_name = match.group(2)
                else:
                    symbol_name = match.group(1)
                open_brace = content.find("{", match.start(), match.end())
                close = _matching_brace(content, open_brace)
                if close is None:
                    continue
                segments.append(
                    _segment(
                        content[match.start() : close + 1],
                        file_context,
                        strategy,
                        symbol_name=symbol_name,
                        declaration_type=declaration_type,
                        class_name="",
                    )
                )

    if not segments:
        segments.append(
            _segment(
                content,
                file_context,
                f"{language}_fallback",
                symbol_name=Path(source_path).stem,
                declaration_type="file",
                class_name="",
            )
        )
    return segments


def _matching_brace(text: str, open_index: int) -> int | None:
    if open_index < 0 or open_index >= len(text) or text[open_index] != "{":
        return None
    depth = 0
    state = "code"
    quote = ""
    index = open_index
    while index < len(text):
        char = text[index]
        next_char = text[index + 1] if index + 1 < len(text) else ""
        if state == "line_comment":
            if char == "\n":
                state = "code"
        elif state == "block_comment":
            if char == "*" and next_char == "/":
                state = "code"
                index += 1
        elif state == "string":
            if char == "\\":
                index += 1
            elif char == quote:
                state = "code"
        else:
            if char == "/" and next_char == "/":
                state = "line_comment"
                index += 1
            elif char == "/" and next_char == "*":
                state = "block_comment"
                index += 1
            elif char in {'"', "'", "`"}:
                state = "string"
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return index
        index += 1
    return None


def _brace_depth(text: str, position: int) -> int:
    depth = 0
    cursor = 0
    while cursor < position:
        open_index = text.find("{", cursor)
        close_index = text.find("}", cursor)
        candidates = [i for i in (open_index, close_index) if i >= 0 and i < position]
        if not candidates:
            break
        index = min(candidates)
        depth += 1 if text[index] == "{" else -1
        cursor = index + 1
    return depth


def _text_segments(content: str, source_path: str) -> list[dict[str, Any]]:
    sentences = [
        item.strip()
        for item in re.split(r"(?<=[.!?])\s+|(?<=[。！？])|\n\s*\n", content.strip())
        if item.strip()
    ]
    if not sentences:
        return []
    groups: list[tuple[str, bool]] = []
    current = [sentences[0]]
    for previous, sentence in zip(sentences, sentences[1:]):
        similarity = _cosine(_sentence_embedding(previous), _sentence_embedding(sentence))
        if similarity < 0.16:
            groups.append((" ".join(current), bool(groups)))
            current = [sentence]
        else:
            current.append(sentence)
    groups.append((" ".join(current), bool(groups)))

    return [
        _segment(
            text,
            f"Document: {Path(source_path).name}\nSection intro: {text[:300]}",
            "semantic_text",
            semantic_boundary=boundary,
        )
        for text, boundary in groups
    ]


def _sentence_embedding(text: str, dim: int = 256) -> list[float]:
    terms = re.findall(r"[a-zA-Z0-9_]+|[\u3400-\u9fff]", text.casefold())
    features = terms + ["\u0001".join(pair) for pair in zip(terms, terms[1:])]
    vector = [0.0] * dim
    for feature in features:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        vector[int.from_bytes(digest, "big") % dim] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))
