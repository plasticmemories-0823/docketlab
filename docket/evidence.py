"""Rebuild an explicitly sourced context on each turn, under a UTF-8 byte budget."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from bridge.contract import Task

LEXEME = re.compile(r"[\u3400-\u9fff]+|[a-zA-Z0-9_]+(?:[\-@./:][A-Za-z0-9]+)*%?")
STOP = {
    "a",
    "an",
    "for",
    "of",
    "the",
    "this",
    "that",
    "it",
    "in",
    "on",
    "and",
    "to",
    "at",
    "we",
    "then",
    "can",
    "be",
    "my",
    "you",
    "is",
    "are",
    "with",
    "use",
    "as",
    "your",
    "from",
    "have",
    "please",
    "do",
    "by",
    "each",
    "following",
    "answer",
    "list",
    "which",
    "will",
    "other",
    "based",
    "using",
    "should",
    "how",
    "what",
    "there",
    "these",
    "or",
}
STANDING = re.compile(
    r"\b(always|must|never|prefer|until further notice|from now on|going forward|in (?:all|future)|format|rule|standing|requirement|previously|correction|instead)\b|"
    r"今后|以后|务必|只要|之前|偏好|纠正|禁止|应该|必须|要求|格式|所有|之后|注意|不要",
    re.IGNORECASE,
)
TIMELINE = re.compile(
    r"(?i)\b(revised|confirmed|updated?|contradict\w*|except|actually|supersede\w*|verified|corrected?|current|as of|final|change\w*|conflict\w*)\b|"
    r"确认|澄清|矛盾|更正|更新|重新|最终|补充|修正|截至|冲突"
)
HEADER = re.compile(r"^#{1,4}\s+|\[(?:user|assistant|tool_result)\]", re.IGNORECASE)


def size(text):
    return len(text.encode("utf8"))


def trim(text, budget):
    return text.encode("utf8")[: max(0, budget)].decode("utf8", "ignore")


def tokens(text: str):
    """Preserve whole identifiers as well as their constituents and CJK bigrams."""
    for match in LEXEME.finditer(text):
        token = match.group(0).casefold()
        if "\u3400" <= token[0] <= "\u9fff":
            if len(token) == 1:
                yield token
            for i in range(len(token) - 1):
                yield token[i : i + 2]
            continue
        if token not in STOP and len(token) < 90:
            yield token
        parts = re.split(r"[\W_]+", token)
        if len(parts) > 1:
            for part in parts:
                if len(part) > 1 and part not in STOP:
                    yield part


def slices(text, width=1240):
    """Split on line boundaries, keeping a short overlap only inside long lines."""
    buf = []
    count = 0
    start = 1
    for number, line in enumerate(text.splitlines(), 1):
        if size(line) > width:
            if buf:
                yield start, "\n".join(buf)
                buf, count = [], 0
            # Work on bytes to avoid quadratic copying of a giant single line.
            raw = line.encode("utf8")
            for offset in range(0, len(raw), width - 90):
                segment = raw[offset : offset + width].decode("utf8", "ignore")
                yield number, segment
                if offset + width >= len(raw):
                    break
            continue
        if buf and (
            count + size(line) + 1 > width
            or (count > width * 0.60 and HEADER.match(line))
        ):
            yield start, "\n".join(buf)
            buf, count = [], 0
        if not buf:
            start = number
        count += size(line) + 1
        buf.append(line)
    if buf:
        yield start, "\n".join(buf)


@dataclass(frozen=True)
class Block:
    key: str
    source: str
    body: str
    terms: Counter
    origin: str
    line: int
    order: int

    def render(self):
        return f"\n[{self.key} | {self.source} | line {self.line}]\n{self.body}\n"


def blocks(task: Task, docs: dict[str, str]):
    streams = []
    for name, text in sorted(docs.items()):
        streams.append(("file", name, text))
    for h in sorted(task.history, key=lambda row: (row.updated_at, row.session_id)):
        streams.append(
            ("history", f"{h.channel} / {h.session_id} / {h.updated_at}", h.text)
        )
    for index, (origin, source, text) in enumerate(streams, 1):
        for i, (line, body) in enumerate(slices(text), 1):
            if not body.strip():
                continue
            yield Block(
                f"S{index}.{i}",
                source,
                body,
                Counter(tokens(body)),
                origin,
                line,
                index,
            )


def _memory(task, capacity):
    """Keep recent turns and older user decisions. Never promote the model's own text to evidence."""
    used = set()
    history = task.conversation
    # When all visible turns fit, a recency window would needlessly lose
    # early requests phrased without any of our preference keywords.
    full = "Dialogue in time order:\n" + "\n".join(
        f"{t.role}: {t.content}" for t in history
    )
    if size(full) <= capacity:
        return full
    decisions = []
    for i, t in reversed(list(enumerate(history))):
        if t.role != "user":
            continue
        for line in reversed(t.content.splitlines()):
            if STANDING.search(line) and line.strip() not in used:
                decisions.append((i, trim(line, 550)))
                used.add(line.strip())
                if len(decisions) >= 20:
                    break
        if len(decisions) >= 20:
            break
    # Budget from newest to oldest, display surviving decisions in time order.
    older = []
    remaining = capacity // 2
    for i, decision in decisions:
        if remaining < 50:
            break
        item = trim(f"User, turn {i + 1}: {decision}", remaining - 1)
        older.append(item)
        remaining -= size(item) + 1
    prior = "\n".join(reversed(older))
    recent = []
    left = capacity - size(prior) - 60
    for turn in reversed(history[-8:]):
        value = turn.content
        if turn.role == "assistant" and size(value) > 920:
            value = trim(value, 660) + " … " + value[-65:]
        item = f"{turn.role}: " + trim(value, min(left - 25, 1500))
        if left < 100 or size(item) > left:
            break
        recent.append(item)
        left -= size(item) + 1
    return prior + "\nRecent dialogue:\n" + "\n".join(reversed(recent))


@dataclass(frozen=True)
class Packet:
    text: str
    keys: tuple[str, ...]
    found: int
    source_count: int
    complete_files: frozenset[str] = frozenset()


def repetitive_tables(task, docs, words):
    """Exclude a repetitive, unreferenced table only for a file-scoped request.

    The table stays in the inventory, and can never count as fully visible.
    An explicit name or any content match brings the source back into scope.
    """
    query = task.message.casefold()
    if not any(name.casefold() in query for name in docs):
        return set()
    if re.search(
        r"\b(all|every|each|entire|whole|across|tables?|spreadsheets?|csv|tsv|logs?)\b"
        r"|全部|所有|每个|整份|全量|表格|逐一|日志",
        query,
    ):
        return set()
    recent = "\n".join(
        t.content.casefold() for t in task.conversation[-6:] if t.role == "user"
    )
    omitted = set()
    for name, text in docs.items():
        if (
            not name.casefold().endswith((".csv", ".tsv", ".jsonl", ".log"))
            or name.casefold() in query
            or name.casefold() in recent
            or size(text) < 8192
            or text.count("\n") < 64
        ):
            continue
        # A single dominant row pattern after digit normalization is strong
        # evidence of repetition. Free-form text is never filtered here.
        lines = text.splitlines()
        patterns = Counter(re.sub(r"\d+", "#", line) for line in lines)
        if patterns.most_common(1)[0][1] < 0.85 * len(lines):
            continue
        if any(
            term in words and (len(term) >= 3 or "\u3400" <= term[0] <= "\u9fff")
            for term in tokens(name + "\n" + text)
        ):
            continue
        omitted.add(name)
    return omitted


def packet(task: Task, docs: dict[str, str], budget=42300) -> Packet:
    if budget < 5000:
        raise ValueError("Context budget is too small")
    available = list(blocks(task, docs))
    current = task.message
    query = Counter(tokens(current))
    recent_query = set(
        tokens(" ".join(t.content for t in task.conversation[-4:] if t.role == "user"))
    )
    omitted = repetitive_tables(task, docs, query.keys() | recent_query)
    chunks = [b for b in available if b.origin != "file" or b.source not in omitted]
    stem = "Latest authorized workspace and conversation excerpts. File names:\n"
    stem += (
        trim(
            "\n".join(
                name + (" [repeated rows omitted]" if name in omitted else "")
                for name in sorted(docs)
            ),
            min(budget // 10, 3100),
        )
        + "\n"
    )
    memo = "\nPrior requests and earlier answers for reference. Recheck past claims against the evidence.\n"
    memo += _memory(task, min(7600, budget // 5))
    room = budget - size(stem) - size(memo) - 2
    if not chunks:
        return Packet(
            stem + memo, (), len(available), 0, frozenset(docs.keys() - omitted)
        )
    df = Counter()
    for chunk in chunks:
        df.update(chunk.terms.keys())
    words = (set(query) | recent_query) & df.keys()
    weights = {
        w: math.log1p((len(chunks) + 0.5) / (df[w] + 0.5)) * (1 if w in query else 0.21)
        for w in words
    }
    # Numbers, durations and compound identifiers carry high discrimination.
    for w in words:
        if len(w) > 2 and (any(c.isdigit() for c in w) or any(c in ".-:@" for c in w)):
            weights[w] *= 1.6
    avg = max(1, sum(sum(b.terms.values()) for b in chunks) / len(chunks))
    ranking = []
    source_hits = defaultdict(list)
    for b in chunks:
        length = sum(b.terms.values()) / avg
        cover = words.intersection(b.terms)
        score = sum(
            weights[w] * 2.2 * b.terms[w] / (b.terms[w] + 1.2 * (0.25 + 0.75 * length))
            for w in sorted(cover)
        )
        base = b.source.casefold()
        if b.origin == "file" and base in current.casefold():
            score += 12
        if b.origin == "history":
            score += 1.3 + min(1.5, b.order / len(chunks))
        if b.line == 1:
            score += 1.2
        if TIMELINE.search(b.body):
            score += 2.0
        score += sum(weights.get(w, 0) for w in sorted(set(tokens(base)))) * 0.6
        ranking.append((score, b, cover))
        source_hits[b.order].append((score, b))
    taken = {}
    per_source = Counter()

    def include(b):
        nonlocal room
        if b.key in taken:
            return False
        cost = size(b.render())
        if cost > room:
            return False
        taken[b.key] = b
        per_source[b.order] += 1
        room -= cost
        return True

    # Preserve user-level preferences. An updated authoritative row may
    # contradict a semantically closer but older document.
    for _, b, _ in ranking:
        if (
            b.source.lower() in ("user.md", "identity.md", "soul.md", "agents.md")
            and b.line < 35
            and room > budget * 0.52
        ):
            include(b)
    # Reserve evidence for distinct IDs in a multi-record request before
    # source diversity can spend the budget on other channels. Match the
    # complete identifier, not an arbitrary date or numeric suffix.
    requested = {
        w
        for w in query
        if w in df
        and len(w) >= 4
        and any(c.isalpha() for c in w)
        and any(c.isdigit() for c in w)
        and df[w] <= max(5, len(chunks) // 6)
    }
    pending = requested.difference(key for b in taken.values() for key in b.terms)
    while pending and room > budget * 0.31:
        candidates = [
            (len(pending & cover), score, b)
            for score, b, cover in ranking
            if pending & cover and b.key not in taken and size(b.render()) <= room
        ]
        if not candidates:
            break
        _, _, focus = max(candidates, key=lambda row: row[:2])
        include(focus)
        pending.difference_update(focus.terms)
    # Reserve a representative from a variety of channels before filling in
    # detail. This avoids one long transcript monopolizing the budget.
    cuts = []
    for group in source_hits.values():
        score, b = max(group, key=lambda row: row[0])
        cuts.append((score, b))
    for score, b in sorted(cuts, key=lambda item: (-item[0], -item[1].order)):
        if room < budget * 0.42:
            break
        include(b)
    # Diversify by source and by query-term coverage. Only a small pool of
    # candidates competes on each pass, even for a multi-megabyte table.
    ranked = sorted(ranking, key=lambda row: (-row[0], row[1].order, row[1].line))[:230]
    covered = set()
    for b in taken.values():
        covered.update(b.terms.keys())
    while room > 100:
        candidates = [
            row
            for row in ranked
            if row[1].key not in taken and size(row[1].render()) <= room
        ]
        if not candidates:
            break

        def utility(row):
            score, b, keys = row
            marginal = sum(weights[w] for w in sorted(keys - covered))
            return (score + 0.9 * marginal + 1.0) / (1 + 0.14 * per_source[b.order])

        _, b, cover = max(candidates, key=utility)
        include(b)
        covered.update(cover)
    ordered = sorted(
        taken.values(), key=lambda b: (b.order, b.line, int(b.key.split(".")[1]))
    )
    payload = stem + "".join(b.render() for b in ordered) + memo
    partial = {b.source for b in available if b.origin == "file" and b.key not in taken}
    return Packet(
        payload,
        tuple(b.key for b in ordered),
        len(available),
        len(per_source),
        frozenset(docs.keys() - partial),
    )
