from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from parse_gemini_takeout import (
    Message,
    extract_messages,
    main,
    render_html,
    safe_fragment,
)


def activity_card(thread_id: str, prompt: str, timestamp: str, response: str) -> str:
    return (
        '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">'
        '<div class="header-cell"><p class="mdl-typography--title">Gemini Apps</p></div>'
        '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">'
        f"Prompted&nbsp;{prompt}<br>{timestamp}<br>{response}"
        "</div>"
        '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 '
        'mdl-typography--text-right"></div>'
        '<div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption">'
        f'<a href="https://gemini.google.com/app/{thread_id}">thread</a>'
        "</div></div></div>"
    )


class GeminiTakeoutParserTests(unittest.TestCase):
    def test_keeps_swedish_text_and_links_existing_local_resources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            resource_directory = Path(directory)
            (resource_directory / "bild å.jpg").write_bytes(b"image")

            rendered = safe_fragment(
                '<p>Smörgås, blåbär, Älvsjö. '
                '<a href="bild%20%C3%A5.jpg">bild.jpg</a></p>',
                resource_directory,
            )

        self.assertIn("Smörgås, blåbär, Älvsjö.", rendered)
        self.assertIn('href="bild%20%C3%A5.jpg"', rendered)
        self.assertIn(
            '<img class="attachment-thumbnail" src="bild%20%C3%A5.jpg" '
            'alt="bild å.jpg" loading="lazy">',
            rendered,
        )
        self.assertNotIn(">bild.jpg</a>", rendered)

    def test_keeps_non_image_local_resources_as_text_links(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            resource_directory = Path(directory)
            (resource_directory / "notes.txt").write_text("notes", encoding="utf-8")

            rendered = safe_fragment(
                '<a href="notes.txt">notes</a>',
                resource_directory,
            )

        self.assertEqual(rendered, '<a href="notes.txt">notes</a>')

    def test_renders_consecutive_image_attachments_on_the_same_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            resource_directory = Path(directory)
            (resource_directory / "first.jpg").write_bytes(b"image")
            (resource_directory / "second.png").write_bytes(b"image")

            rendered = safe_fragment(
                '<p>Attached 2 files.</p><br>- '
                '<a href="first.jpg">first.jpg</a><br>- '
                '<a href="second.png">second.png</a><br>',
                resource_directory,
            )

        self.assertIn(
            'href="first.jpg" target="_blank" rel="noopener noreferrer">'
            '<img class="attachment-thumbnail" src="first.jpg"',
            rendered,
        )
        self.assertIn(
            '</a> <a class="attachment-link" href="second.png"',
            rendered,
        )
        self.assertNotIn('</a><br>- <a class="attachment-link"', rendered)
        self.assertEqual(rendered.count('<img class="attachment-thumbnail"'), 2)

    def test_drops_local_links_that_escape_source_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            rendered = safe_fragment(
                '<a href="../outside.jpg">outside</a>',
                Path(directory),
            )

        self.assertNotIn("<a ", rendered)
        self.assertIn("outside", rendered)

    def test_groups_and_sorts_messages_and_labels_threads_by_first_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            html_source = (
                "<html><body>"
                + activity_card(
                    "a12b",
                    "Andra prompten",
                    "Dec 24, 2026, 4:55:01 PM CET",
                    "<p>Svar två</p>",
                )
                + activity_card(
                    "a12b",
                    "Första prompten",
                    "Dec 24, 2026, 4:50:01 PM CET",
                    "<p>Svar ett</p>",
                )
                + activity_card(
                    "b34c",
                    "Annan chatt",
                    "Dec 24, 2026, 4:47:51 PM CET",
                    "<p>Äldre svar</p>",
                )
                + "</body></html>"
            )

            threads = extract_messages(html_source, Path(directory))
            pages = render_html(threads, "MyActivity.html")

        messages = threads["a12b"]
        index = pages["index.html"]
        chat = pages["a12b.html"]
        self.assertEqual([message.prompt for message in messages], ["Första prompten", "Andra prompten"])
        self.assertIn('href="a12b.html"', index)
        self.assertIn('href="a12b.html" target="_blank" rel="noopener noreferrer"', index)
        self.assertIn(">Första prompten<time", index)
        self.assertIn("Latest: Dec 24, 2026, 04:55:01 PM CET", index)
        self.assertLess(index.index('href="a12b.html"'), index.index('href="b34c.html"'))
        self.assertNotIn('<body class="chat-page">', index)
        self.assertIn(
            ".chat-page { box-sizing: border-box; max-width: 1800px; width: 96%; }",
            chat,
        )
        self.assertIn('<body class="chat-page">', chat)
        self.assertIn(
            ".prompt { background: var(--prompt-bg); border-color: var(--prompt-border); "
            "color: var(--prompt-text); }",
            chat,
        )
        self.assertIn(
            ".response { background: var(--response-bg); "
            "border-color: var(--response-border); color: var(--response-text); "
            "white-space: normal; }",
            chat,
        )
        self.assertIn(".response p:empty { display: none; }", chat)
        self.assertIn("@media (prefers-color-scheme: dark)", chat)
        self.assertIn("--response-bg: #30343b;", chat)
        self.assertIn("--response-border: #aeb8c4;", chat)
        self.assertIn("<h1>Första prompten</h1>", chat)

    def test_main_writes_chat_pages_and_rebases_resource_links(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source_directory = Path(directory)
            (source_directory / "photo.jpg").write_bytes(b"image")
            source = (
                "<html><body>"
                + activity_card(
                    "a12b",
                    'Se <a href="photo.jpg">bilden</a>',
                    "Dec 24, 2026, 4:47:51 PM CET",
                    "<p>Svar</p>",
                )
                + "</body></html>"
            )
            (source_directory / "MyActivity.html").write_text(source, encoding="utf-8")

            output_directory = main(source_directory)

            index = (output_directory / "index.html").read_text(encoding="utf-8")
            chat = (output_directory / "a12b.html").read_text(encoding="utf-8")

        self.assertEqual(output_directory, source_directory / "GeminiChats")
        self.assertIn('href="a12b.html"', index)
        self.assertIn('href="../photo.jpg"', chat)
        self.assertIn(
            'href="../photo.jpg" target="_blank" rel="noopener noreferrer"',
            chat,
        )
        self.assertIn('src="../photo.jpg"', chat)
        self.assertIn('alt="photo.jpg"', chat)
        self.assertNotIn(">bilden</a>", chat)
        self.assertIn("Se ", chat)

    def test_json_format_writes_unicode_grouped_messages_beside_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source_directory = Path(directory)
            source = (
                "<html><body>"
                + activity_card(
                    "a12b",
                    "Första prompten",
                    "Dec 24, 2026, 4:47:51 PM CET",
                    "<p>Grönt är skönt</p>",
                )
                + "</body></html>"
            )
            (source_directory / "MyActivity.html").write_text(source, encoding="utf-8")

            output_directory = main(source_directory, "json")
            data = json.loads(
                (output_directory / "conversations.json").read_text(encoding="utf-8")
            )

        self.assertEqual(output_directory, source_directory / "GeminiChats")
        self.assertEqual(data["threads"][0]["firstPrompt"], "Första prompten")
        self.assertEqual(data["threads"][0]["messages"][0]["response"], "Grönt är skönt")


if __name__ == "__main__":
    unittest.main()
