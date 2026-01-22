# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A Python tool that crawls websites, captures full-page screenshots using Playwright, and generates an interactive HTML sitemap viewer. Designed for designers who need visual documentation of website structure.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt
playwright install chromium

# Run the crawler
python crawler.py
```

## Architecture

The entire application is in `crawler.py` (~1000 lines), organized into these sections:

- **Config class** (lines 36-91): All configurable settings - target URL, viewport size, crawl limits, exclusion patterns, concurrency, and screenshot behavior
- **URL utilities** (lines 98-207): Functions for normalizing URLs, checking internal links, and converting URLs to filesystem paths
- **SitemapBuilder** (lines 213-424): Builds hierarchical tree from crawled pages, exports to JSON and generates self-contained HTML viewer
- **WebsiteCrawler** (lines 431-1028): Main crawler with async parallel processing, lazy-content handling via progressive scroll, viewport stitching for virtual-scroll sites

## Key Technical Details

**Full-Page Screenshot** (`capture_viewport_stitched`): Captures complete page content by:
1. Closing popups in both the main document and embedded iframes (handles sites with content in iframes like `wpframe`)
2. Removing overlay elements (cookie banners, accessibility widgets)
3. Resizing the viewport to match content height
4. Taking a single full-page screenshot

**Iframe Popup Handling**: Many sites embed their main content in iframes (e.g., Pantheon CMS sites). The crawler detects these frames and closes popups within them by finding close buttons and removing modal containers.

**Lazy Loading Detection** (`needs_scrolling`): Adaptive optimization that skips scrolling on static pages by detecting lazy-loading indicators like `loading="lazy"` attributes or tall pages.

**Concurrency**: Uses multiple browser contexts and pages with asyncio semaphore to crawl pages in parallel (`MAX_CONCURRENT_PAGES`).

## Output

Results are saved to `output/`:
- `index.html` - Interactive thumbnail browser
- `sitemap.json` - Structured data with page tree
- `screenshots/` - PNG files mirroring site URL structure

## Configuration

Edit the `Config` class in `crawler.py` to change:
- `BASE_URL` - target website
- `MAX_PAGES` - safety limit for large sites
- `EXCLUDE_PATTERNS` - regex list for URLs to skip
- `USE_VIEWPORT_STITCHING` - toggle between stitching and native full-page screenshots
