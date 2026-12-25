#!/usr/bin/env python3
"""Convert a Google Takeout Gemini Apps export to a thread-oriented HTML archive."""

from __future__ import annotations

import argparse
import html
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


CARD_RE = re.compile(
    r'<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">'
    r"(.*?)(?=<div class=\"outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp\">|</body>)",
    re.DOTALL,
)
BODY_RE = re.compile(
    r'<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">'
    r"(.*?)"
    r'<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 '
    r'mdl-typography--text-right">',
    re.DOTALL,
)
TIMESTAMP_RE = re.compile(
    r"(?P<date>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s+\d{1,2},\s+\d{4},\s+\d{1,2}:\d{2}:\d{2}\s*(?:AM|PM))"
    r"\s*(?P<zone>CET|CEST)",
    re.IGNORECASE,
)
THREAD_RE = re.compile(r'href="https://gemini\.google\.com/app/([a-f0-9]+)"')
PROMPT_RE = re.compile(r"^\s*Prompted(?:\s|&nbsp;|&#160;)", re.IGNORECASE)

ALLOWED_TAGS = {
    "a",
    "blockquote",
    "br",
    "code",
    "div",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "li",
    "ol",
    "p",
    "pre",
    "s",
    "strong",
    "sub",
    "sup",
    "u",
    "ul",
}
VOID_TAGS = {"br", "hr"}
IMAGE_EXTENSIONS = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"}
ATTACHMENT_SEPARATOR_RE = re.compile(
    r'(</a>)<br>\s*[-–•]\s*(?=<a class="attachment-link")'
)


@dataclass(frozen=True)
class Message:
    timestamp: datetime
    prompt: str
    response: str


class SafeFragmentParser(HTMLParser):
    """Keep basic formatting and safe links from an exported message fragment."""

    def __init__(self, resource_directory: Path) -> None:
        super().__init__(convert_charrefs=True)
        self.resource_directory = resource_directory.resolve()
        self.parts: list[str] = []
        self.open_tags: list[str] = []
        self.skipping_tag: str | None = None
        self.skipping_image_link_depth = 0

    def _safe_href(self, href: str) -> tuple[str, bool] | None:
        parts = urlsplit(href.strip())
        if parts.scheme.lower() in {"http", "https"} and parts.netloc:
            return href, True
        if parts.scheme or parts.netloc or not parts.path:
            return None

        relative_path = unquote(parts.path)
        resource_path = (self.resource_directory / relative_path).resolve()
        try:
            safe_relative_path = resource_path.relative_to(self.resource_directory)
        except ValueError:
            return None
        if not resource_path.is_file():
            return None
        return quote(safe_relative_path.as_posix(), safe="/"), False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skipping_tag:
            return
        if self.skipping_image_link_depth:
            if tag == "a":
                self.skipping_image_link_depth += 1
            return
        if tag in {"script", "style"}:
            self.skipping_tag = tag
            return
        if tag not in ALLOWED_TAGS:
            return

        if tag == "a":
            href = next((value for name, value in attrs if name == "href" and value), None)
            safe_href = self._safe_href(href) if href else None
            if safe_href:
                href_value, is_external = safe_href
                rel = ' rel="noreferrer"' if is_external else ""
                image_path = unquote(urlsplit(href).path) if not is_external else ""
                if Path(image_path).suffix.lower() in IMAGE_EXTENSIONS:
                    filename = Path(image_path).name or "Image attachment"
                    escaped_href = html.escape(href_value, quote=True)
                    alt = html.escape(filename, quote=True)
                    self.parts.append(
                        f'<a class="attachment-link" href="{escaped_href}" '
                        'target="_blank" rel="noopener noreferrer">'
                        f'<img class="attachment-thumbnail" src="{escaped_href}" '
                        f'alt="{alt}" loading="lazy"></a>'
                    )
                    self.skipping_image_link_depth = 1
                    return
                self.parts.append(
                    f'<a href="{html.escape(href_value, quote=True)}"{rel}>'
                )
                self.open_tags.append(tag)
            return

        self.parts.append(f"<{tag}>")
        if tag not in VOID_TAGS:
            self.open_tags.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.skipping_tag:
            if tag == self.skipping_tag:
                self.skipping_tag = None
            return
        if self.skipping_image_link_depth:
            if tag == "a":
                self.skipping_image_link_depth -= 1
            return
        if tag not in self.open_tags:
            return
        while self.open_tags:
            open_tag = self.open_tags.pop()
            self.parts.append(f"</{open_tag}>")
            if open_tag == tag:
                break

    def handle_data(self, data: str) -> None:
        if not self.skipping_tag and not self.skipping_image_link_depth:
            self.parts.append(html.escape(data))

    def get_html(self) -> str:
        while self.open_tags:
            self.parts.append(f"</{self.open_tags.pop()}>")
        return "".join(self.parts).strip()


def safe_fragment(fragment: str, resource_directory: Path) -> str:
    parser = SafeFragmentParser(resource_directory)
    parser.feed(fragment)
    parser.close()
    return ATTACHMENT_SEPARATOR_RE.sub(r"\1 ", parser.get_html())


def parse_timestamp(match: re.Match[str]) -> datetime:
    date_text = match.group("date").replace("\u00a0", " ").replace("\u202f", " ")
    date_text = re.sub(r"\s+", " ", date_text).strip()
    parsed = datetime.strptime(date_text, "%b %d, %Y, %I:%M:%S %p")
    offset = timedelta(hours=2 if match.group("zone").upper() == "CEST" else 1)
    zone_name = match.group("zone").upper()
    return parsed.replace(tzinfo=timezone(offset, zone_name))


def extract_messages(source: str, resource_directory: Path) -> dict[str, list[Message]]:
    threads: dict[str, list[Message]] = {}

    for card_number, card_match in enumerate(CARD_RE.finditer(source), start=1):
        card = card_match.group(1)
        body_match = BODY_RE.search(card)
        if not body_match:
            continue

        body = body_match.group(1)
        prompt_match = PROMPT_RE.match(body)
        if not prompt_match:
            continue

        timestamp_match = TIMESTAMP_RE.search(body, prompt_match.end())
        if not timestamp_match:
            raise ValueError(f"Prompt record {card_number} has an unrecognized timestamp.")

        thread_match = THREAD_RE.search(card)
        if not thread_match:
            raise ValueError(f"Prompt record {card_number} has no Gemini thread link.")

        prompt = body[prompt_match.end() : timestamp_match.start()]
        prompt = re.sub(r"<br\s*/?>\s*$", "", prompt, count=1, flags=re.IGNORECASE)
        response = body[timestamp_match.end() :]
        response = re.sub(r"^\s*<br\s*/?>", "", response, count=1, flags=re.IGNORECASE)
        thread_id = thread_match.group(1)
        threads.setdefault(thread_id, []).append(
            Message(
                timestamp=parse_timestamp(timestamp_match),
                prompt=safe_fragment(prompt, resource_directory),
                response=safe_fragment(response, resource_directory),
            )
        )

    for messages in threads.values():
        messages.sort(key=lambda message: message.timestamp)
    return threads


def prompt_label(prompt_html: str, limit: int = 120) -> str:
    plain_text = html.unescape(re.sub(r"<[^>]*>", " ", prompt_html))
    plain_text = re.sub(r"\s+", " ", plain_text).strip()
    if len(plain_text) <= limit:
        return plain_text or "(empty prompt)"
    return plain_text[: limit - 1].rstrip() + "…"


class PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = next((value for name, value in attrs if name == "href" and value), "")
            self.links.append((href, len(self.parts)))
        elif tag == "br" or tag in {"blockquote", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "pre"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.links:
            href, start = self.links.pop()
            link_text = "".join(self.parts[start:]).strip()
            if href and href != link_text:
                self.parts.append(f" ({href})")
        elif tag in {"blockquote", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "pre"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def get_text(self) -> str:
        text = "".join(self.parts).replace("\u00a0", " ").replace("\u202f", " ")
        text = re.sub(r"[ \t]+(?=\n)", "", text)
        text = re.sub(r"\n[ \t]+", "\n", text)
        text = re.sub(r"[ \t]+", " ", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def fragment_to_text(fragment: str) -> str:
    parser = PlainTextParser()
    parser.feed(fragment)
    parser.close()
    return parser.get_text()


def sort_threads(threads: dict[str, list[Message]]) -> list[tuple[str, list[Message]]]:
    return sorted(threads.items(), key=lambda item: item[1][0].timestamp)


def rebase_local_resource_links(fragment: str) -> str:
    def rebase(match: re.Match[str]) -> str:
        attribute = match.group(1)
        resource = html.unescape(match.group(2))
        parsed = urlsplit(resource)
        if parsed.scheme or parsed.netloc or not parsed.path or parsed.path.startswith("/"):
            return match.group(0)
        return f'{attribute}="../{html.escape(resource, quote=True)}"'

    return re.sub(r'\b(href|src)="([^"]+)"', rebase, fragment)


PAGE_STYLE = """
    :root { color-scheme: light dark; font: 16px/1.55 system-ui, sans-serif; }
    :root {
        --prompt-bg: #e8f1ff;
        --prompt-border: #2463b4;
        --prompt-text: #172b45;
        --response-bg: #e8f6ec;
        --response-border: #24733b;
        --response-text: #183522;
    }
    @media (prefers-color-scheme: dark) {
        :root {
            --prompt-bg: #1d3554;
            --prompt-border: #78aef5;
            --prompt-text: #f0f5ff;
            --response-bg: #30343b;
            --response-border: #aeb8c4;
            --response-text: #f1f3f5;
        }
    }
    body { max-width: 1100px; margin: 0 auto; padding: 1.5rem; }
    .chat-page { box-sizing: border-box; max-width: 1800px; width: 96%; }
    header { border-bottom: 1px solid #8886; margin-bottom: 1.5rem; padding-bottom: 1rem; }
    .summary, .muted { color: #777; }
    input[type="search"] { box-sizing: border-box; max-width: 34rem; padding: .7rem; width: 100%; }
    nav { margin: 1.5rem 0 2rem; }
    nav ul { columns: 2; padding-left: 1.5rem; }
    nav li { break-inside: avoid; margin-bottom: .35rem; }
    nav a { display: flex; flex-direction: column; }
    nav time { color: #777; font-size: .85rem; }
    a { color: #5686e8; }
    .thread-title { align-items: baseline; display: flex; flex-wrap: wrap; gap: .5rem 1rem; }
    .thread-title h2 { margin: 0; }
    .message { border: 1px solid #8885; border-radius: .6rem; margin: 1rem 0; overflow: hidden; }
    .message time { display: block; font-size: .9rem; padding: .65rem 1rem; }
    .prompt, .response { border-left: 5px solid; padding: .8rem 1rem; overflow-wrap: anywhere; }
    .prompt { background: var(--prompt-bg); border-color: var(--prompt-border); color: var(--prompt-text); }
    .response { background: var(--response-bg); border-color: var(--response-border); color: var(--response-text); white-space: normal; }
    .response p:empty { display: none; }
    .attachment-link { display: inline-block; }
    .attachment-thumbnail { border-radius: .35rem; display: block; height: auto; max-height: 480px; max-width: min(100%, 560px); object-fit: contain; }
    .message-label { font-size: .78rem; font-weight: 700; letter-spacing: .04em; margin-bottom: .4rem; text-transform: uppercase; }
    .empty-response { color: #777; font-style: italic; }
    pre { overflow-x: auto; white-space: pre; }
    [hidden] { display: none !important; }
    @media (max-width: 650px) { body { padding: 1rem; } nav ul { columns: 1; } }
"""


def html_document(
    title: str,
    body: str,
    script: str,
    body_class: str | None = None,
) -> str:
    body_tag = (
        f'<body class="{html.escape(body_class, quote=True)}">'
        if body_class
        else "<body>"
    )
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>{html.escape(title)}</title>",
            f"<style>{PAGE_STYLE}</style>",
            "</head>",
            body_tag,
            body,
            f"<script>{script}</script>",
            "</body>",
            "</html>",
        ]
    )


def render_index_html(threads: dict[str, list[Message]], source_name: str) -> str:
    sorted_threads = sorted(
        threads.items(),
        key=lambda item: item[1][-1].timestamp,
        reverse=True,
    )
    message_count = sum(len(messages) for _, messages in sorted_threads)
    parts = [
        "<header>",
        "<h1>Gemini conversation archive</h1>",
        f'<p class="summary">{message_count:,} messages in {len(sorted_threads):,} chats · '
        f"Source: {html.escape(source_name)}</p>",
        '<label for="search">Search chats</label><br>',
        '<input id="search" type="search" placeholder="Search chat prompts">',
        "</header>",
        '<nav aria-label="Chats"><h2>Chats</h2><ul id="chat-list">',
    ]

    for thread_id, messages in sorted_threads:
        first_message = messages[0]
        last_message = messages[-1]
        label = prompt_label(first_message.prompt)
        parts.append(
            f'<li class="chat-item"><a href="{html.escape(thread_id, quote=True)}.html" '
            'target="_blank" rel="noopener noreferrer" '
            f'title="{html.escape(prompt_label(first_message.prompt, limit=1000), quote=True)}">'
            f"{html.escape(label)}"
            f'<time datetime="{last_message.timestamp.isoformat()}">Latest: '
            f'{last_message.timestamp.strftime("%b %d, %Y, %I:%M:%S %p %Z")}</time></a></li>'
        )
    parts.append("</ul></nav>")
    script = """
        const search = document.getElementById("search");
        search.addEventListener("input", () => {
            const query = search.value.trim().toLocaleLowerCase();
            document.querySelectorAll(".chat-item").forEach((item) => {
                item.hidden = !item.textContent.toLocaleLowerCase().includes(query);
            });
        });
    """
    return html_document("Gemini conversation archive", "\n".join(parts), script)


def render_chat_html(thread_id: str, messages: list[Message]) -> str:
    first_message = messages[0]
    last_message = messages[-1]
    title = prompt_label(first_message.prompt, limit=1000)
    parts = [
        '<header><p><a href="index.html">← All chats</a></p>',
        f"<h1>{html.escape(title)}</h1>",
        f'<p class="summary">{first_message.timestamp.strftime("%b %d, %Y")} – '
        f'{last_message.timestamp.strftime("%b %d, %Y")} · {len(messages)} messages</p>',
        '<label for="search">Search this chat</label><br>',
        '<input id="search" type="search" placeholder="Search prompts and responses">',
        f'<p><a href="https://gemini.google.com/app/{html.escape(thread_id, quote=True)}" '
        'rel="noreferrer">Open in Gemini</a></p></header>',
    ]
    for message in messages:
        timestamp = message.timestamp
        parts.extend(
            [
                '<article class="message">',
                f'<time datetime="{timestamp.isoformat()}">'
                f'{timestamp.strftime("%b %d, %Y, %I:%M:%S %p %Z")}</time>',
                '<div class="prompt"><div class="message-label">Prompt</div>',
                rebase_local_resource_links(message.prompt),
                "</div>",
                '<div class="response"><div class="message-label">Response</div>',
            ]
        )
        if message.response:
            parts.append(rebase_local_resource_links(message.response))
        else:
            parts.append('<span class="empty-response">No response text in export.</span>')
        parts.extend(["</div>", "</article>"])
    script = """
        const search = document.getElementById("search");
        search.addEventListener("input", () => {
            const query = search.value.trim().toLocaleLowerCase();
            document.querySelectorAll(".message").forEach((message) => {
                message.hidden = !message.textContent.toLocaleLowerCase().includes(query);
            });
        });
    """
    return html_document(title, "\n".join(parts), script, body_class="chat-page")


def render_html(
    threads: dict[str, list[Message]],
    source_name: str,
) -> dict[str, str]:
    sorted_threads = sort_threads(threads)
    pages = {"index.html": render_index_html(threads, source_name)}
    for thread_id, messages in sorted_threads:
        pages[f"{thread_id}.html"] = render_chat_html(thread_id, messages)
    return pages


def render_json(threads: dict[str, list[Message]], source_name: str) -> str:
    chats = []
    message_count = 0
    sorted_threads = sort_threads(threads)
    for thread_id, messages in sorted_threads:
        message_count += len(messages)
        chats.append(
            {
                "threadId": thread_id,
                "firstPrompt": fragment_to_text(messages[0].prompt),
                "lastMessageTimestamp": messages[-1].timestamp.isoformat(),
                "messages": [
                    {
                        "timestamp": message.timestamp.isoformat(),
                        "prompt": fragment_to_text(message.prompt),
                        "response": fragment_to_text(message.response),
                    }
                    for message in messages
                ],
            }
        )
    return json.dumps(
        {
            "sourceFile": source_name,
            "threadCount": len(chats),
            "messageCount": message_count,
            "threads": chats,
        },
        ensure_ascii=False,
        indent=2,
    )


def main(source_directory: Path, output_format: str = "html") -> Path:
    if output_format not in {"html", "json"}:
        raise ValueError(f"Unsupported output format: {output_format}")
    source_directory = source_directory.expanduser().resolve()
    if not source_directory.is_dir():
        raise NotADirectoryError(f"Source directory does not exist: {source_directory}")

    source_path = source_directory / "MyActivity.html"
    if not source_path.is_file():
        raise FileNotFoundError(f"Could not find {source_path}")

    source = source_path.read_text(encoding="utf-8-sig")
    threads = extract_messages(source, source_directory)
    if not threads:
        raise ValueError(f"No Gemini prompt records were found in {source_path}")

    output_directory = source_directory / "GeminiChats"
    output_directory.mkdir(parents=True, exist_ok=True)
    if output_format == "html":
        for filename, page in render_html(threads, source_path.name).items():
            (output_directory / filename).write_text(page, encoding="utf-8")
    else:
        (output_directory / "conversations.json").write_text(
            render_json(threads, source_path.name),
            encoding="utf-8",
        )
    message_count = sum(len(messages) for messages in threads.values())
    print(
        f"Wrote {message_count:,} messages across {len(threads):,} chats "
        f"to {output_directory}"
    )
    return output_directory


if __name__ == "__main__":
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument(
        "source_directory",
        type=Path,
        help="Directory containing MyActivity.html and its linked resource files",
    )
    argument_parser.add_argument(
        "--format",
        choices=("html", "json"),
        default="html",
        help="Output format (default: html)",
    )
    arguments = argument_parser.parse_args()
    main(arguments.source_directory, arguments.format)
