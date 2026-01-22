# Website Screenshot Crawler

A Python tool to crawl websites, capture screenshots of each page, and generate an interactive visual sitemap for designers.

## Features

- Crawls websites recursively, discovering pages via links
- Captures full-page screenshots at configurable viewport sizes
- Generates a hierarchical sitemap (JSON format)
- Creates an interactive HTML viewer with thumbnails
- Respects rate limiting to be kind to servers
- Configurable exclusion patterns (skip login pages, search results, etc.)

## Installation

1. Ensure you have Python 3.10+ installed

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Install Playwright browsers:
   ```bash
   playwright install chromium
   ```

## Usage

### Basic Usage

Edit the `BASE_URL` in `crawler.py` to your target site, then run:

```bash
python crawler.py
```

### Configuration

Open `crawler.py` and modify the `Config` class:

```python
class Config:
    BASE_URL = "https://www.sundance.org"  # Target website
    MAX_PAGES = 100                         # Safety limit
    DELAY_BETWEEN_PAGES = 1.0              # Seconds between requests
    VIEWPORT_WIDTH = 1440                   # Desktop width
    FULL_PAGE = True                        # Capture full scrollable page
```

### Exclusion Patterns

The `EXCLUDE_PATTERNS` list uses regex to skip certain URLs:

```python
EXCLUDE_PATTERNS = [
    r'/search',      # Skip search pages
    r'/login',       # Skip auth pages
    r'\?',           # Skip URLs with query params
]
```

## Output

After running, you'll find in the `output/` directory:

```
output/
├── index.html          # Interactive visual browser
├── sitemap.json        # Structured data (for further processing)
└── screenshots/
    ├── index.png
    ├── about/
    │   ├── index.png
    │   └── team.png
    └── festival/
        └── program.png
```

### HTML Viewer

Open `output/index.html` in a browser to see:
- Thumbnail previews of each page
- Hierarchical folder structure
- Click to view full screenshot
- External links to live pages

### JSON Sitemap

The `sitemap.json` contains:
- Flat list of all pages with metadata
- Tree structure of the site hierarchy
- Timestamps and page titles

## Customisation Ideas

### Mobile Screenshots

Add a second viewport configuration:

```python
VIEWPORTS = [
    {'width': 1440, 'height': 900, 'suffix': 'desktop'},
    {'width': 375, 'height': 812, 'suffix': 'mobile'},
]
```

### Authentication

For password-protected sites, add cookies or login flow:

```python
# After creating context
await context.add_cookies([{
    'name': 'session',
    'value': 'your-session-cookie',
    'domain': 'example.com',
    'path': '/'
}])
```

### Screenshot Quality

Playwright supports different image formats:

```python
await page.screenshot(
    path=str(full_path),
    full_page=True,
    type='jpeg',        # or 'png' (default)
    quality=80          # for jpeg only
)
```

## Troubleshooting

### "Timeout loading page"

Increase the timeout in `Config`:
```python
TIMEOUT = 60000  # 60 seconds
```

### Pages missing dynamic content

Increase the wait time after page load:
```python
await page.wait_for_timeout(2000)  # 2 seconds
```

### Too many pages being crawled

Reduce `MAX_PAGES` or add more `EXCLUDE_PATTERNS`.

## How It Works

1. **Initialisation**: Starts with the base URL in a queue
2. **Crawl Loop**: Pops URLs from queue, visits each one
3. **Screenshot**: Captures the page using headless Chrome
4. **Link Extraction**: Parses HTML to find internal links
5. **Queue Management**: Adds new links, skips duplicates
6. **Output Generation**: Creates JSON sitemap and HTML viewer

## Dependencies

- **Playwright**: Headless browser automation (Chrome/Firefox/WebKit)
- **BeautifulSoup4**: HTML parsing for link extraction
- **lxml**: Fast HTML parser backend

## Licence

MIT - use freely for any purpose.
