"""Extract code blocks from LLM responses."""

import re
from dataclasses import dataclass


@dataclass
class CodeBlock:
    """A code block extracted from an LLM response."""

    language: str
    code: str
    start_pos: int
    end_pos: int


def extract_code_blocks(text: str) -> list[CodeBlock]:
    """
    Extract all code blocks from markdown-formatted text.

    Handles:
    - ```language ... ``` fenced blocks
    - ``` ... ``` blocks without language specifier
    - Indented code blocks (4 spaces)

    Args:
        text: The raw LLM response text

    Returns:
        List of CodeBlock objects
    """
    blocks: list[CodeBlock] = []

    # Pattern for fenced code blocks with optional language
    fenced_pattern = r"```(\w*)\n(.*?)```"
    for match in re.finditer(fenced_pattern, text, re.DOTALL):
        language = match.group(1) or "unknown"
        code = match.group(2).strip()
        if code:
            blocks.append(
                CodeBlock(
                    language=language,
                    code=code,
                    start_pos=match.start(),
                    end_pos=match.end(),
                )
            )

    # If no fenced blocks found, check for indented code
    if not blocks:
        indented_blocks = extract_indented_code(text)
        blocks.extend(indented_blocks)

    return blocks


def extract_indented_code(text: str) -> list[CodeBlock]:
    """Extract code from indented blocks (4 spaces or 1 tab)."""
    blocks: list[CodeBlock] = []
    lines = text.split("\n")
    current_block: list[str] = []
    start_pos = 0
    in_block = False

    for i, line in enumerate(lines):
        is_code_line = line.startswith("    ") or line.startswith("\t")

        if is_code_line:
            if not in_block:
                start_pos = sum(len(l) + 1 for l in lines[:i])
                in_block = True
            # Remove indentation
            current_block.append(line[4:] if line.startswith("    ") else line[1:])
        else:
            if in_block and current_block:
                code = "\n".join(current_block).strip()
                if code:
                    blocks.append(
                        CodeBlock(
                            language="unknown",
                            code=code,
                            start_pos=start_pos,
                            end_pos=sum(len(l) + 1 for l in lines[:i]),
                        )
                    )
                current_block = []
                in_block = False

    # Handle final block
    if current_block:
        code = "\n".join(current_block).strip()
        if code:
            blocks.append(
                CodeBlock(
                    language="unknown",
                    code=code,
                    start_pos=start_pos,
                    end_pos=len(text),
                )
            )

    return blocks


def merge_code_blocks(blocks: list[CodeBlock], language_filter: str | None = None) -> str:
    """
    Merge multiple code blocks into a single string.

    Args:
        blocks: List of CodeBlock objects
        language_filter: Optional language to filter by (e.g., 'python')

    Returns:
        Merged code as a single string
    """
    filtered = blocks
    if language_filter:
        filtered = [b for b in blocks if b.language.lower() == language_filter.lower()]

    return "\n\n".join(block.code for block in filtered)


def detect_language(code: str) -> str:
    """
    Attempt to detect the programming language of a code snippet.

    Uses simple heuristics based on common patterns.
    """
    code_lower = code.lower()

    # Python indicators
    if any(
        indicator in code_lower
        for indicator in ["def ", "import ", "from ", "class ", "print(", "if __name__"]
    ):
        return "python"

    # JavaScript/TypeScript indicators
    if any(
        indicator in code_lower
        for indicator in ["function ", "const ", "let ", "var ", "=>", "async ", "await "]
    ):
        if "interface " in code_lower or ": string" in code_lower or ": number" in code_lower:
            return "typescript"
        return "javascript"

    # SQL indicators
    if any(
        indicator in code_lower
        for indicator in ["select ", "insert ", "update ", "delete ", "create table"]
    ):
        return "sql"

    # HTML indicators
    if any(indicator in code_lower for indicator in ["<!doctype", "<html", "<div", "<script"]):
        return "html"

    # Shell/Bash indicators
    if any(indicator in code_lower for indicator in ["#!/bin/", "echo ", "export ", "sudo "]):
        return "bash"

    return "unknown"
