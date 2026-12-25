# Gemini Takeout Parser

Parse a Google Takeout Gemini Apps `MyActivity.html` export into a searchable,
thread-grouped HTML archive or JSON.

## Usage

Run the script with the directory containing `MyActivity.html`. HTML is the
default output format:

```powershell
python .\parse_gemini_takeout.py "C:\path\to\Takeout\My Activity\Gemini Apps"
```

Choose JSON with `--format json`:

```powershell
python .\parse_gemini_takeout.py "C:\path\to\Takeout\My Activity\Gemini Apps" --format json
```

Output is written to a `GeminiChats` folder in the source directory. HTML mode
creates `index.html` with links to every chat and one `<thread-id>.html` page per
chat. Local links to exported resources such as images are rebased to the source
directory. Local image attachments are displayed as clickable thumbnails;
external HTTP(S) links and non-image file links are retained. JSON mode writes
`conversations.json` in the same output folder. It contains `threadId`,
`firstPrompt`, `lastMessageTimestamp`, and chronological `messages` with
ISO-8601 timestamps and Unicode text.

Chats are grouped by their Gemini thread ID and sorted by first message time.
Messages within each chat are sorted oldest to newest. The index uses each
thread's first prompt as its label, shows the latest message timestamp, and
lists chats from newest to oldest by that timestamp. Index links and image
thumbnails open in a new browser tab. Chat pages use a wider responsive layout
on desktop. Prompt and response panels have separate high-contrast colors and
accent borders, including colors tuned for dark mode. Response HTML collapses
redundant whitespace-only line breaks while preserving explicit line breaks.
Consecutive image attachments appear on the same line.

The parser requires Python 3.10 or newer, uses only the standard library, and
reads/writes UTF-8.

## Tests

```powershell
python -m unittest discover -s tests
```
