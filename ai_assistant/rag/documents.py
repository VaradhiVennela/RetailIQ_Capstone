"""Markdown document loading and section-aware, size-bounded chunking."""

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_TOKEN_PATTERN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_GENERATED_AT_PATTERN = re.compile(
    r"^Generated at UTC:\s*(\S+)\s*$", re.MULTILINE
)
_SNAPSHOT_PATTERN = re.compile(
    r"^Snapshot fingerprint:\s*(sha256:[a-f0-9]{64})\s*$", re.MULTILINE
)


@dataclass(frozen=True)
class KnowledgeDocument:
    source_document_id: str
    source_filename: str
    content: str
    content_hash: str
    snapshot_version: str
    document_type: str
    generated_at_utc: str


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    content: str
    metadata: dict[str, str | int]


def sha256_text(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def load_documents(knowledge_base_dir: Path) -> list[KnowledgeDocument]:
    """Load Markdown files in a stable order and fingerprint each snapshot."""
    if not knowledge_base_dir.is_dir():
        raise FileNotFoundError(
            f"Knowledge-base directory is missing: {knowledge_base_dir}"
        )
    documents: list[KnowledgeDocument] = []
    seen_ids: set[str] = set()
    for path in sorted(knowledge_base_dir.rglob("*.md")):
        raw_content = path.read_bytes()
        content = raw_content.decode("utf-8")
        content_hash = sha256_text(raw_content)
        snapshot_match = _SNAPSHOT_PATTERN.search(content)
        document_id = path.stem
        if document_id in seen_ids:
            raise ValueError(
                f"Duplicate knowledge document ID {document_id!r}; "
                "Markdown basenames must be unique."
            )
        seen_ids.add(document_id)
        generated_at_match = _GENERATED_AT_PATTERN.search(content)
        documents.append(
            KnowledgeDocument(
                source_document_id=document_id,
                source_filename=path.relative_to(knowledge_base_dir).as_posix(),
                content=content,
                content_hash=content_hash,
                snapshot_version=(
                    snapshot_match.group(1)
                    if snapshot_match
                    else f"sha256:{content_hash}"
                ),
                document_type=(
                    "analytical_reference"
                    if "generated" in path.relative_to(knowledge_base_dir).parts
                    else "knowledge"
                ),
                generated_at_utc=(
                    generated_at_match.group(1) if generated_at_match else ""
                ),
            )
        )
    if not documents:
        raise ValueError(f"No Markdown documents found in {knowledge_base_dir}.")
    return documents


def _markdown_sections(content: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    current_title = "Overview"
    current_lines: list[str] = []
    for line in content.splitlines():
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            if any(part.strip() for part in current_lines):
                sections.append((current_title, current_lines))
            current_title = heading.group(1).strip()
            current_lines = []
        else:
            current_lines.append(line)
    if any(part.strip() for part in current_lines):
        sections.append((current_title, current_lines))
    return [
        (title, "\n".join(lines).strip())
        for title, lines in sections
        if "\n".join(lines).strip()
    ]


def chunk_document(
    document: KnowledgeDocument,
    *,
    max_tokens: int = 180,
    token_counter: Callable[[str], int] | None = None,
) -> list[DocumentChunk]:
    """Split by Markdown section and keep every chunk within the token limit."""
    if not 1 <= max_tokens <= 256:
        raise ValueError("max_tokens must be between 1 and the model limit of 256.")
    count_tokens = token_counter or (
        lambda value: len(_TOKEN_PATTERN.findall(value))
    )
    chunks: list[DocumentChunk] = []
    seen_content_hashes: set[str] = set()
    chunk_index = 0
    for section, text in _markdown_sections(document.content):
        section_prefix = f"{document.source_document_id}. Section: {section}.\n"
        if count_tokens(section_prefix) > max_tokens:
            raise ValueError(
                f"Section prefix exceeds the {max_tokens}-token chunk limit."
            )
        token_groups: list[str] = []
        current_group = ""

        def split_oversized_word(
            word: str, prefix: str = section_prefix
        ) -> list[str]:
            pending = [word]
            fragments: list[str] = []
            while pending:
                fragment = pending.pop()
                if count_tokens(prefix + fragment) <= max_tokens:
                    fragments.append(fragment)
                elif len(fragment) == 1:
                    raise ValueError(
                        f"Unable to split content within the {max_tokens}-token limit."
                    )
                else:
                    midpoint = len(fragment) // 2
                    pending.extend((fragment[midpoint:], fragment[:midpoint]))
            return fragments

        for word in text.split():
            candidate = f"{current_group} {word}".strip()
            if count_tokens(section_prefix + candidate) <= max_tokens:
                current_group = candidate
                continue
            if current_group:
                token_groups.append(current_group)
                current_group = ""
            if count_tokens(section_prefix + word) <= max_tokens:
                current_group = word
            else:
                token_groups.extend(split_oversized_word(word))
        if current_group:
            token_groups.append(current_group)
        for body in token_groups:
            chunk_content = f"{section_prefix}{body}".strip()
            content_hash = sha256_text(chunk_content.encode("utf-8"))
            if content_hash in seen_content_hashes:
                continue
            seen_content_hashes.add(content_hash)
            stable_material = (
                f"{document.source_document_id}\0{section}\0{content_hash}"
            )
            chunk_id = hashlib.sha256(stable_material.encode("utf-8")).hexdigest()[:32]
            chunks.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    content=chunk_content,
                    metadata={
                        "source_document_id": document.source_document_id,
                        "source_filename": document.source_filename,
                        "section": section,
                        "document_type": document.document_type,
                        "snapshot_version": document.snapshot_version,
                        "content_hash": content_hash,
                        "chunk_index": chunk_index,
                        "generated_at_utc": document.generated_at_utc,
                    },
                )
            )
            chunk_index += 1
    return chunks
