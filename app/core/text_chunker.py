"""
Conversational text chunker for Cyber Phase 3.

Splits long AI responses into natural, speakable chunks for low-latency
first-audio playback and natural prosody pauses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

_COMMON_ABBREVIATIONS = (
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "vs", "etc",
    "eg", "ie", "am", "pm", "approx", "dept", "est", "govt",
)

_PROTECTED_PERIOD = "\uE000"  # Private use unicode character for temporary masking
_PROTECTED_COLON = "\uE001"   # Masking for time colons (e.g. 4:30)


@dataclass
class TextChunk:
    """A speakable chunk of text with natural pause metadata."""
    text: str
    pause_duration: float = 0.25
    is_first: bool = False
    is_final: bool = False
    index: int = 0


class TextChunker:
    """
    Intelligent conversational text chunker.
    
    Splits text across:
      1. Paragraph breaks
      2. Sentence boundaries (. ! ? ।)
      3. Clause boundaries (, ; : -- —) when sentences are long or for fast first-audio
    """

    def __init__(
        self,
        first_chunk_max_chars: int = 60,
        max_chunk_chars: int = 140,
        min_chunk_chars: int = 15,
    ) -> None:
        self.first_chunk_max_chars = max(20, first_chunk_max_chars)
        self.max_chunk_chars = max(self.first_chunk_max_chars, max_chunk_chars)
        self.min_chunk_chars = min(15, min_chunk_chars)

    def _mask_protected_patterns(self, text: str) -> str:
        """Masks periods/colons in abbreviations, decimals, times, and URLs to prevent false splits."""
        # 1. Mask URLs
        def mask_url(m):
            return m.group(0).replace(".", _PROTECTED_PERIOD).replace(":", _PROTECTED_COLON)

        text = re.sub(r"https?://[^\s<>]+", mask_url, text)
        text = re.sub(r"www\.[^\s<>]+", mask_url, text)
        text = re.sub(r"\b[a-zA-Z0-9.-]+\.(com|org|net|io|in|ai|gov|edu)\b", mask_url, text)

        # 2. Mask decimal numbers (e.g. 3.14, $100.50)
        def mask_decimal(m):
            return m.group(1) + _PROTECTED_PERIOD + m.group(2)

        text = re.sub(r"(\d+)\.(\d+)", mask_decimal, text)

        # 3. Mask times like 4:30 or 12:45
        def mask_time(m):
            return m.group(1) + _PROTECTED_COLON + m.group(2)

        text = re.sub(r"(\d+):(\d+)", mask_time, text)

        # 4. Mask known abbreviations (e.g. Dr., e.g., i.e.)
        for abbr in _COMMON_ABBREVIATIONS:
            pattern = re.compile(rf"\b({abbr})\.", re.IGNORECASE)
            text = pattern.sub(rf"\1{_PROTECTED_PERIOD}", text)

        # 5. Multi-letter acronyms with dots like U.S.A.
        text = re.sub(r"([A-Za-z])\.([A-Za-z])\.", rf"\1{_PROTECTED_PERIOD}\2{_PROTECTED_PERIOD}", text)

        return text

    def _unmask(self, text: str) -> str:
        return text.replace(_PROTECTED_PERIOD, ".").replace(_PROTECTED_COLON, ":")

    def _determine_pause(self, text: str, is_paragraph_end: bool = False) -> float:
        """Calculates natural prosodic pause duration based on terminating punctuation."""
        stripped = text.strip()
        if is_paragraph_end:
            return 0.45
        if not stripped:
            return 0.10
        last_char = stripped[-1]
        if last_char in (".", "!", "?", "।"):
            return 0.35
        if last_char in (",", ";", ":", "-", "—"):
            return 0.15
        if stripped.endswith("..."):
            return 0.30
        return 0.20

    def chunk_text(self, text: str) -> List[TextChunk]:
        """
        Main entry point: splits text into an ordered list of TextChunk objects.
        """
        if not text or not text.strip():
            return []

        cleaned = text.strip()
        masked = self._mask_protected_patterns(cleaned)

        raw_chunks: list[tuple[str, bool]] = []  # (chunk_text, is_paragraph_end)

        # 1. Split on paragraphs
        paragraphs = re.split(r"(\n\s*\n|\r\n\s*\r\n)", masked)

        for p_idx, para in enumerate(paragraphs):
            para = para.strip()
            if not para:
                continue

            is_para_end = (p_idx < len(paragraphs) - 1)

            # Split paragraph into sentences on [.!?।] followed by space or end
            sentence_parts = re.split(r"([.!?।]+(?:\s+|$))", para)
            sentences: list[str] = []
            curr = ""
            for part in sentence_parts:
                if not part:
                    continue
                curr += part
                if re.search(r"[.!?।]+(?:\s+|$)", part):
                    if curr.strip():
                        sentences.append(curr.strip())
                    curr = ""
            if curr.strip():
                sentences.append(curr.strip())

            for s_idx, sentence in enumerate(sentences):
                sentence_is_para_end = is_para_end and (s_idx == len(sentences) - 1)
                
                is_first_overall = (len(raw_chunks) == 0)
                limit = self.first_chunk_max_chars if is_first_overall else self.max_chunk_chars

                if len(sentence) > limit:
                    sub_chunks = self._split_sentence(sentence, is_first=is_first_overall)
                    for sc_idx, sc in enumerate(sub_chunks):
                        sc_is_para_end = sentence_is_para_end and (sc_idx == len(sub_chunks) - 1)
                        raw_chunks.append((sc, sc_is_para_end))
                else:
                    raw_chunks.append((sentence, sentence_is_para_end))

        # Build final TextChunk list
        result: list[TextChunk] = []
        total = len(raw_chunks)

        for i, (chunk_str, is_para_end) in enumerate(raw_chunks):
            unmasked_str = self._unmask(chunk_str).strip()
            if not unmasked_str:
                continue

            pause = self._determine_pause(unmasked_str, is_paragraph_end=is_para_end)
            result.append(
                TextChunk(
                    text=unmasked_str,
                    pause_duration=pause,
                    is_first=(i == 0),
                    is_final=(i == total - 1),
                    index=i,
                )
            )

        if result:
            result[0].is_first = True
            result[-1].is_final = True
            for idx, c in enumerate(result):
                c.index = idx

        return result

    def _split_sentence(self, sentence: str, is_first: bool = False) -> list[str]:
        """
        Splits a long sentence at natural clause boundaries (, ; : - —).
        """
        limit = self.first_chunk_max_chars if is_first else self.max_chunk_chars
        chunks: list[str] = []
        remaining = sentence

        while len(remaining) > limit:
            search_window = remaining[: limit + 10]
            splits = list(re.finditer(r"([,;:\u2014]|\s+--\s+)\s+", search_window))

            best_split = None
            for s in reversed(splits):
                if s.end() >= self.min_chunk_chars:
                    best_split = s
                    break

            if best_split:
                split_point = best_split.end()
                chunk = remaining[:split_point].strip()
                chunks.append(chunk)
                remaining = remaining[split_point:].strip()
                limit = self.max_chunk_chars
            else:
                words = remaining[:limit].rsplit(" ", 1)
                if len(words) > 1 and len(words[0]) >= self.min_chunk_chars:
                    chunk = words[0].strip()
                    chunks.append(chunk)
                    remaining = remaining[len(chunk):].strip()
                else:
                    chunk = remaining[:limit].strip()
                    chunks.append(chunk)
                    remaining = remaining[len(chunk):].strip()
                limit = self.max_chunk_chars

        if remaining.strip():
            chunks.append(remaining.strip())

        return chunks


def chunk_text_for_speech(
    text: str,
    first_chunk_max_chars: int = 60,
    max_chunk_chars: int = 140,
) -> list[TextChunk]:
    """Convenience function returning TextChunk list with default settings."""
    chunker = TextChunker(
        first_chunk_max_chars=first_chunk_max_chars,
        max_chunk_chars=max_chunk_chars,
    )
    return chunker.chunk_text(text)


def clean_text_for_speech(text: str, max_chars: int = 1100) -> str:
    """
    Sanitizes AI/Command output into natural spoken text:
    - If the response contains a spoken summary followed by a Markdown table or section
      (e.g., summary\n\n### or summary\n\n|), returns the conversational summary (up to max_chars)!
    - Strips markdown formatting tokens: headers (#), bold/italic (*, _), table pipes (|), code fences.
    - Preserves numbered items (1. api, 2. BUILDER CRUSOR...) and folder/account names intact.
    - Allows full spoken responses up to 900-1200 characters (~6-10 sentences) so Cyber reads
      out full listings without premature sentence truncation.
    """
    if not text:
        return ""

    raw = text.strip()

    # 1. If text has a leading summary before markdown tables or cards
    m_split = re.split(r"\n\s*(?:#{1,6}\s+|\|---|\|[^\n]+\|)", raw, maxsplit=1)
    if len(m_split) > 1 and len(m_split[0].strip()) >= 15:
        candidate = m_split[0].strip()
        candidate = re.sub(r"[*_~`#]", "", candidate)
        candidate = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", candidate)
        candidate = re.sub(r"https?://[^\s<>]+", "", candidate)
        candidate = re.sub(r"\s+", " ", candidate).strip()
        if len(candidate) > max_chars:
            sentences = re.split(r"(?<=[.!?\u0964:])\s+", candidate)
            out_s = []
            cur_l = 0
            for s in sentences:
                s_strip = s.strip()
                if not s_strip:
                    continue
                if cur_l + len(s_strip) > max_chars and out_s:
                    break
                out_s.append(s_strip)
                cur_l += len(s_strip)
            if out_s:
                candidate = " ".join(out_s)
            else:
                candidate = candidate[:max_chars].rsplit(" ", 1)[0] + "..."
        if candidate:
            return candidate

    # 2. General markdown strip
    cleaned = re.sub(r"```[^\n]*\n.*?```", "", raw, flags=re.DOTALL)
    cleaned = re.sub(r"\|[^\n]*\|", "", cleaned)  # remove table rows
    cleaned = re.sub(r"^#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*+]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"[*_~`]", "", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://[^\s<>]+", "", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n", cleaned).strip()

    # 3. Only if longer than max_chars (1100), trim at sentence boundaries
    if len(cleaned) > max_chars:
        sentences = re.split(r"(?<=[.!?\u0964])\s+", cleaned)
        out_sentences = []
        cur_len = 0
        for s in sentences:
            s_strip = s.strip()
            if not s_strip:
                continue
            if cur_len + len(s_strip) > max_chars and out_sentences:
                break
            out_sentences.append(s_strip)
            cur_len += len(s_strip)
        if out_sentences:
            cleaned = " ".join(out_sentences)
        else:
            cleaned = cleaned[:max_chars].rsplit(" ", 1)[0] + "..."

    return re.sub(r"\s+", " ", cleaned).strip()
