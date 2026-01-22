"""
Website Screenshot Crawler
--------------------------
A tool to crawl a website, capture screenshots, and generate a visual sitemap.

This script demonstrates:
- Async programming with asyncio
- Web scraping with Playwright (headless browser automation)
- URL parsing and normalisation
- File system operations
- JSON data handling
- HTML generation

Author: Built as a learning project
"""

import asyncio
import json
import re
import os
from datetime import datetime
from urllib.parse import urljoin, urlparse, urlunparse
from pathlib import Path
from collections import defaultdict

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from bs4 import BeautifulSoup
from PIL import Image
import io


# =============================================================================
# CONFIGURATION
# =============================================================================

class Config:
    """
    Central configuration for the crawler.
    Modify these values to customise behaviour.
    """
    
    # The website to crawl - change this to your target
    BASE_URL = "https://festival.sundance.org/"
    
    # Where to save outputs
    OUTPUT_DIR = Path("output")
    SCREENSHOTS_DIR = OUTPUT_DIR / "screenshots"
    
    # Screenshot settings
    VIEWPORT_WIDTH = 1440      # Desktop width in pixels
    VIEWPORT_HEIGHT = 900      # Viewport height (full page captures more)
    FULL_PAGE = True           # Capture entire scrollable page vs just viewport
    
    # Crawling behaviour
    MAX_PAGES = 100            # Safety limit - increase for larger sites
    DELAY_BETWEEN_PAGES = 0.5  # Seconds - delay between page crawls
    TIMEOUT = 60000            # Milliseconds to wait for page load

    # Concurrency settings
    MAX_CONCURRENT_PAGES = 4   # Number of pages to crawl in parallel
    BROWSER_CONTEXTS = 2       # Number of browser contexts to use

    # Page loading settings (optimized for speed)
    WAIT_AFTER_LOAD = 1000         # Ms to wait after page load event
    SCROLL_STEP_WAIT = 400         # Ms to wait at each scroll position
    WAIT_AFTER_SCROLL = 1000       # Ms to wait after scrolling completes
    IMAGE_LOAD_TIMEOUT = 10000     # Ms to wait for images to load (0 to disable)
    PROGRESSIVE_SCROLL = True      # Scroll incrementally to trigger lazy content
    WAIT_FOR_NETWORK_IDLE = True   # Wait for network to settle after scrolling
    NETWORK_IDLE_TIMEOUT = 5000    # Ms to wait for network idle (reduced from 10s)
    ADAPTIVE_SCROLL = True         # Skip scrolling on static pages

    # Viewport stitching (for sites with virtual scrolling)
    USE_VIEWPORT_STITCHING = True  # Capture viewport-by-viewport and stitch
    STITCH_OVERLAP = 50            # Pixels of overlap between captures to avoid seams
    STITCH_WAIT = 500              # Ms to wait at each viewport position before capture
    
    # What to include/exclude
    EXCLUDE_PATTERNS = [
        r'/search',            # Search results pages
        r'/cart',              # Shopping cart
        r'/login',             # Login pages
        r'/account',           # Account pages
        r'\?',                 # URLs with query parameters
        r'#',                  # Anchor links
        r'/api/',              # API endpoints
        r'\.pdf$',             # PDF files
        r'\.jpg$',             # Image files
        r'\.png$',
        r'\.gif$',
    ]


# =============================================================================
# URL UTILITIES
# =============================================================================

def normalise_url(url: str, base_url: str) -> str | None:
    """
    Convert a URL to its canonical form.
    
    This handles:
    - Relative URLs (e.g., "/about" -> "https://example.com/about")
    - Trailing slashes (removed for consistency)
    - Fragment identifiers (removed, e.g., "#section")
    
    Args:
        url: The URL to normalise (can be relative or absolute)
        base_url: The base URL for resolving relative links
    
    Returns:
        Normalised URL string, or None if invalid
    
    Example:
        >>> normalise_url("/about/team", "https://example.com")
        "https://example.com/about/team"
    """
    # Join with base URL to handle relative paths
    full_url = urljoin(base_url, url)
    
    # Parse into components
    parsed = urlparse(full_url)
    
    # Only process HTTP(S) URLs
    if parsed.scheme not in ('http', 'https'):
        return None
    
    # Remove trailing slash (except for root)
    path = parsed.path.rstrip('/') if parsed.path != '/' else '/'
    
    # Reconstruct without fragment or query (for cleaner deduplication)
    normalised = urlunparse((
        parsed.scheme,
        parsed.netloc,
        path,
        '',  # params
        '',  # query (we exclude these - see EXCLUDE_PATTERNS)
        ''   # fragment
    ))
    
    return normalised


def is_internal_url(url: str, base_url: str) -> bool:
    """
    Check if a URL belongs to the same domain as the base URL.
    
    We only want to crawl pages on the target site, not external links.
    
    Args:
        url: The URL to check
        base_url: The base URL to compare against
    
    Returns:
        True if same domain, False otherwise
    """
    parsed_url = urlparse(url)
    parsed_base = urlparse(base_url)
    
    # Compare just the domain (netloc = network location)
    return parsed_url.netloc == parsed_base.netloc


def should_exclude(url: str, patterns: list[str]) -> bool:
    """
    Check if a URL matches any exclusion pattern.
    
    Args:
        url: The URL to check
        patterns: List of regex patterns to match against
    
    Returns:
        True if URL should be excluded
    """
    for pattern in patterns:
        if re.search(pattern, url, re.IGNORECASE):
            return True
    return False


def url_to_filepath(url: str, base_url: str) -> Path:
    """
    Convert a URL to a filesystem path for saving screenshots.
    
    Example:
        https://example.com/about/team -> about/team.png
        https://example.com/ -> index.png
    
    Args:
        url: The page URL
        base_url: The base URL (to calculate relative path)
    
    Returns:
        Path object for the screenshot file
    """
    parsed = urlparse(url)
    path = parsed.path.strip('/')
    
    if not path:
        return Path("index.png")
    
    # Replace slashes with directory separators
    # Clean up any characters that might cause issues
    safe_path = re.sub(r'[<>:"|?*]', '_', path)
    
    return Path(safe_path + ".png")


# =============================================================================
# SITEMAP BUILDER
# =============================================================================

class SitemapBuilder:
    """
    Builds a hierarchical representation of the site structure.
    
    This creates a tree structure from URLs that can be:
    - Saved as JSON for programmatic use
    - Rendered as an interactive HTML tree
    """
    
    def __init__(self):
        self.pages = []  # List of all discovered pages
    
    def add_page(self, url: str, title: str, screenshot_path: str):
        """Record a page that was crawled."""
        self.pages.append({
            'url': url,
            'title': title,
            'screenshot': screenshot_path,
            'crawled_at': datetime.now().isoformat()
        })
    
    def build_tree(self) -> dict:
        """
        Convert flat list of URLs into a nested tree structure.
        
        Example output:
        {
            "name": "root",
            "children": {
                "about": {
                    "name": "about",
                    "page": {...},
                    "children": {
                        "team": {"name": "team", "page": {...}}
                    }
                }
            }
        }
        """
        tree = {"name": "root", "children": {}}
        
        for page in self.pages:
            parsed = urlparse(page['url'])
            path_parts = [p for p in parsed.path.split('/') if p]
            
            # Navigate/create path in tree
            current = tree
            for part in path_parts:
                if part not in current.get('children', {}):
                    if 'children' not in current:
                        current['children'] = {}
                    current['children'][part] = {"name": part, "children": {}}
                current = current['children'][part]
            
            # Attach page data to this node
            current['page'] = page
        
        return tree
    
    def to_json(self) -> str:
        """Export as JSON string."""
        return json.dumps({
            'pages': self.pages,
            'tree': self.build_tree(),
            'total_pages': len(self.pages),
            'generated_at': datetime.now().isoformat()
        }, indent=2)
    
    def to_html(self, base_url: str) -> str:
        """
        Generate an interactive HTML page for browsing screenshots.
        
        This creates a self-contained HTML file with:
        - Collapsible tree navigation
        - Thumbnail previews
        - Click to view full screenshot
        """
        tree = self.build_tree()
        
        def render_tree_node(node: dict, depth: int = 0) -> str:
            """Recursively render tree as HTML."""
            html_parts = []
            
            if 'page' in node:
                page = node['page']
                title = page['title'] or node['name']
                # Use relative path for screenshots
                screenshot = page['screenshot']
                html_parts.append(f'''
                    <div class="page-item" style="margin-left: {depth * 20}px;">
                        <a href="{screenshot}" target="_blank" class="page-link">
                            <img src="{screenshot}" class="thumbnail" loading="lazy">
                            <span class="page-title">{title}</span>
                        </a>
                        <a href="{page['url']}" class="external-link" target="_blank">↗</a>
                    </div>
                ''')
            elif depth > 0:
                html_parts.append(f'''
                    <div class="folder" style="margin-left: {depth * 20}px;">
                        <span class="folder-name">📁 {node['name']}</span>
                    </div>
                ''')
            
            for child_name, child_node in sorted(node.get('children', {}).items()):
                html_parts.append(render_tree_node(child_node, depth + 1))
            
            return '\n'.join(html_parts)
        
        tree_html = render_tree_node(tree)
        
        return f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Site Screenshot Map - {base_url}</title>
    <style>
        * {{
            box-sizing: border-box;
        }}
        
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            margin: 0;
            padding: 20px;
            background: #f5f5f5;
            color: #333;
        }}
        
        h1 {{
            margin-bottom: 10px;
        }}
        
        .meta {{
            color: #666;
            margin-bottom: 30px;
        }}
        
        .page-item {{
            display: flex;
            align-items: center;
            gap: 12px;
            padding: 8px 12px;
            margin: 4px 0;
            background: white;
            border-radius: 8px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
            transition: transform 0.1s, box-shadow 0.1s;
        }}
        
        .page-item:hover {{
            transform: translateY(-1px);
            box-shadow: 0 2px 8px rgba(0,0,0,0.15);
        }}
        
        .page-link {{
            display: flex;
            align-items: center;
            gap: 12px;
            text-decoration: none;
            color: inherit;
            flex: 1;
        }}
        
        .thumbnail {{
            width: 120px;
            height: 75px;
            object-fit: cover;
            object-position: top;
            border-radius: 4px;
            border: 1px solid #ddd;
        }}
        
        .page-title {{
            font-size: 14px;
            font-weight: 500;
        }}
        
        .external-link {{
            color: #666;
            text-decoration: none;
            padding: 4px 8px;
        }}
        
        .external-link:hover {{
            color: #000;
        }}
        
        .folder {{
            padding: 8px 12px;
            font-weight: 600;
            color: #555;
        }}
        
        .folder-name {{
            font-size: 13px;
        }}
    </style>
</head>
<body>
    <h1>📸 Site Screenshot Map</h1>
    <p class="meta">
        {base_url}<br>
        {len(self.pages)} pages captured • Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}
    </p>
    
    <div class="tree">
        {tree_html}
    </div>
</body>
</html>'''


# =============================================================================
# MAIN CRAWLER
# =============================================================================

class WebsiteCrawler:
    """
    The main crawler class that orchestrates the entire process.
    
    Usage:
        crawler = WebsiteCrawler(Config.BASE_URL)
        await crawler.run()
    """
    
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip('/')
        self.visited: set[str] = set()          # URLs we've already processed
        self.queue: list[str] = [self.base_url] # URLs waiting to be processed
        self.sitemap = SitemapBuilder()
        
        # Ensure output directories exist
        Config.SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    async def needs_scrolling(self, page) -> bool:
        """
        Detect if a page likely has lazy-loaded content that needs scrolling.

        Returns False for static pages where scrolling would be wasteful.
        """
        if not Config.ADAPTIVE_SCROLL:
            return True  # Always scroll if adaptive is disabled

        # Check for common lazy-loading indicators
        has_lazy_indicators = await page.evaluate('''
            () => {
                // Check for lazy loading attributes
                const lazyImages = document.querySelectorAll('img[loading="lazy"], img[data-src], img[data-lazy]');
                if (lazyImages.length > 0) return true;

                // Check for infinite scroll containers
                const infiniteScroll = document.querySelector('[data-infinite-scroll], .infinite-scroll');
                if (infiniteScroll) return true;

                // Check for common framework lazy-load classes
                const lazyContainers = document.querySelectorAll('.lazy-load, .lazy, [data-lazy-load]');
                if (lazyContainers.length > 0) return true;

                // Check if page is taller than 2 viewports (likely has more content)
                if (document.body.scrollHeight > window.innerHeight * 2) return true;

                return false;
            }
        ''')

        return has_lazy_indicators

    async def progressive_scroll(self, page):
        """
        Scroll through the page incrementally to trigger lazy-loaded content.

        This simulates a user scrolling down the page, which triggers
        IntersectionObserver-based lazy loading that many modern sites use.
        """
        # Check if page needs scrolling (adaptive optimization)
        if not await self.needs_scrolling(page):
            return  # Skip scrolling for static pages

        viewport_height = Config.VIEWPORT_HEIGHT
        scroll_step = viewport_height // 2  # Smaller steps for better coverage

        # Get the full page height
        page_height = await page.evaluate('document.body.scrollHeight')

        # Scroll down in steps to trigger lazy loading
        current_position = 0
        while current_position < page_height:
            await page.evaluate(f'window.scrollTo(0, {current_position})')
            await page.wait_for_timeout(Config.SCROLL_STEP_WAIT)

            # Page height may increase as content loads
            new_height = await page.evaluate('document.body.scrollHeight')
            if new_height > page_height:
                page_height = new_height

            current_position += scroll_step

        # Brief pause at bottom
        await page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
        await page.wait_for_timeout(Config.WAIT_AFTER_SCROLL)

        # Wait for network to become idle
        if Config.WAIT_FOR_NETWORK_IDLE:
            try:
                await page.wait_for_load_state('networkidle', timeout=Config.NETWORK_IDLE_TIMEOUT)
            except PlaywrightTimeout:
                pass  # Continue if network doesn't settle

        # Return to top for the screenshot
        await page.evaluate('window.scrollTo(0, 0)')
        await page.wait_for_timeout(300)

    async def wait_for_images(self, page):
        """
        Wait for all images to finish loading.

        Uses JavaScript to check the 'complete' property of all img elements.
        Includes timeout handling to avoid hanging on broken images.
        """
        if Config.IMAGE_LOAD_TIMEOUT <= 0:
            return

        try:
            await page.wait_for_function(
                '''
                () => {
                    const images = Array.from(document.images);
                    if (images.length === 0) return true;
                    return images.every(img => img.complete || img.naturalWidth > 0);
                }
                ''',
                timeout=Config.IMAGE_LOAD_TIMEOUT
            )
        except PlaywrightTimeout:
            # Some images may be broken or very slow - continue anyway
            print(f"    ⚠ Image load timeout - proceeding with screenshot")

    async def extract_links(self, page, current_url: str) -> list[str]:
        """
        Extract all links from a page and filter to valid internal URLs.
        
        Args:
            page: Playwright page object
            current_url: The URL of the current page
        
        Returns:
            List of normalised, valid URLs to crawl
        """
        # Get the page HTML
        content = await page.content()
        soup = BeautifulSoup(content, 'lxml')
        
        links = []
        
        # Find all anchor tags with href attributes
        for anchor in soup.find_all('a', href=True):
            href = anchor['href']
            
            # Normalise the URL
            normalised = normalise_url(href, current_url)
            if not normalised:
                continue
            
            # Check if it's internal
            if not is_internal_url(normalised, self.base_url):
                continue
            
            # Check exclusion patterns
            if should_exclude(normalised, Config.EXCLUDE_PATTERNS):
                continue
            
            # Skip if already visited or queued
            if normalised in self.visited or normalised in self.queue:
                continue
            
            links.append(normalised)
        
        return links
    
    async def capture_viewport_stitched(self, page) -> Image.Image:
        """
        Capture the full page screenshot.

        This method:
        1. Waits for page content to fully load (not just initial load event)
        2. Closes popups (including those inside iframes)
        3. Scrolls to trigger lazy-loaded content
        4. Removes fixed elements that would cause empty space
        5. Takes a full-page screenshot
        """
        viewport_width = Config.VIEWPORT_WIDTH
        viewport_height = Config.VIEWPORT_HEIGHT

        # Step 1: Wait for page to be fully loaded
        # Wait for network to be idle (no pending requests for 500ms)
        try:
            await page.wait_for_load_state('networkidle', timeout=10000)
        except PlaywrightTimeout:
            pass

        # Wait for any loading spinners to disappear
        try:
            await page.wait_for_function(
                '''
                () => {
                    const loaders = document.querySelectorAll('[class*="loading"], [class*="loader"], [class*="spinner"]');
                    for (const loader of loaders) {
                        const style = window.getComputedStyle(loader);
                        if (style.display !== 'none' && style.visibility !== 'hidden' && loader.offsetParent !== null) {
                            return false;
                        }
                    }
                    return true;
                }
                ''',
                timeout=10000
            )
        except PlaywrightTimeout:
            pass

        # Step 2: Close popups in main document
        for _ in range(3):
            try:
                await page.keyboard.press('Escape')
                await page.wait_for_timeout(200)
            except:
                pass

        # Step 3: Handle iframes - close popups and wait for content
        for f in page.frames:
            if f.url and ('pantheon' in f.url or 'cms' in f.url):
                try:
                    # Wait for iframe content to load
                    try:
                        await f.wait_for_load_state('networkidle', timeout=10000)
                    except:
                        pass

                    # Wait for loading indicators in iframe to disappear
                    try:
                        await f.wait_for_function(
                            '''
                            () => {
                                const loaders = document.querySelectorAll('[class*="loading"], [class*="loader"], .loading_symbol');
                                for (const loader of loaders) {
                                    if (loader.offsetParent !== null) return false;
                                }
                                return true;
                            }
                            ''',
                            timeout=15000
                        )
                    except:
                        pass

                    # Wait for actual content to be present (not just loaded)
                    # Look for common content indicators like headers, main content
                    try:
                        await f.wait_for_function(
                            '''
                            () => {
                                // Check for meaningful content
                                const mainContent = document.querySelector('main, article, .content, [role="main"]');
                                if (!mainContent) return false;
                                // Check that it has substantial content
                                return mainContent.innerText.length > 100;
                            }
                            ''',
                            timeout=10000
                        )
                    except:
                        pass

                    # Try clicking close buttons for popups
                    for close_selector in ['a._close', 'button._close', '[class*="_close"]',
                                           'button[aria-label="Close"]', '.close-button']:
                        try:
                            btn = f.locator(close_selector).first
                            if await btn.count() > 0:
                                await btn.click(force=True, timeout=2000)
                                await page.wait_for_timeout(500)
                                break
                        except:
                            pass

                    # Remove popup containers
                    await f.evaluate('''
                        () => {
                            const selectors = ['.popup', '.modal', '[class*="popup"]', '[class*="modal"]'];
                            selectors.forEach(sel => {
                                document.querySelectorAll(sel).forEach(el => {
                                    if (el.offsetWidth > 200 && el.offsetHeight > 200) {
                                        el.remove();
                                    }
                                });
                            });
                        }
                    ''')
                except:
                    pass

        # Step 4: Remove overlay elements from main document
        await page.evaluate('''
            () => {
                const removeSelectors = [
                    '.cky-modal',
                    '.cky-consent-container',
                    '.cky-consent-bar',
                    '.cky-overlay',
                    '[class*="cky-"]',
                    '[class*="cookie-consent"]',
                    '[class*="cookie-banner"]',
                    '[role="dialog"]',
                    '[aria-modal="true"]',
                    '.userway_p5',
                    '[class*="userway"]',
                ];
                removeSelectors.forEach(selector => {
                    document.querySelectorAll(selector).forEach(el => el.remove());
                });
            }
        ''')

        await page.wait_for_timeout(300)

        # Step 5: Scroll through page in iframe to trigger lazy content
        for f in page.frames:
            if f.url and ('pantheon' in f.url or 'cms' in f.url):
                try:
                    frame_height = await f.evaluate('document.body.scrollHeight')
                    current_scroll = 0
                    while current_scroll < frame_height:
                        await f.evaluate(f'window.scrollTo(0, {current_scroll})')
                        await page.wait_for_timeout(200)
                        new_height = await f.evaluate('document.body.scrollHeight')
                        if new_height > frame_height:
                            frame_height = new_height
                        current_scroll += viewport_height

                    # Return to top
                    await f.evaluate('window.scrollTo(0, 0)')
                    await page.wait_for_timeout(300)
                except:
                    pass

        # Step 6: Remove fixed/sticky elements that cause empty space at bottom
        # These elements will be positioned at the bottom of the tall viewport otherwise
        await page.evaluate('''
            () => {
                document.querySelectorAll('*').forEach(el => {
                    try {
                        const style = window.getComputedStyle(el);
                        if (style.position === 'fixed' || style.position === 'sticky') {
                            // Remove help buttons, chat widgets, accessibility widgets
                            const className = el.className || '';
                            const id = el.id || '';
                            if (className.includes('help') || className.includes('chat') ||
                                className.includes('userway') || className.includes('launcher') ||
                                id.includes('help') || id.includes('chat') || id.includes('launcher')) {
                                el.remove();
                            }
                        }
                    } catch(e) {}
                });
            }
        ''')

        # Also remove in iframes
        for f in page.frames:
            if f.url and f != page.main_frame:
                try:
                    await f.evaluate('''
                        () => {
                            document.querySelectorAll('*').forEach(el => {
                                try {
                                    const style = window.getComputedStyle(el);
                                    if (style.position === 'fixed' || style.position === 'sticky') {
                                        const className = el.className || '';
                                        if (className.includes('help') || className.includes('chat') ||
                                            className.includes('launcher')) {
                                            el.remove();
                                        }
                                    }
                                } catch(e) {}
                            });
                        }
                    ''')
                except:
                    pass

        await page.wait_for_timeout(300)

        # Step 7: Get content height - check both main document and iframes
        content_height = await page.evaluate('document.body.scrollHeight')
        for f in page.frames:
            if f.url and f != page.main_frame:
                try:
                    frame_height = await f.evaluate('document.body.scrollHeight')
                    content_height = max(content_height, frame_height)
                except:
                    pass

        # Step 8: Resize viewport to capture full content (no extra buffer)
        await page.set_viewport_size({'width': viewport_width, 'height': content_height})
        await page.wait_for_timeout(500)

        # Wait for images to load
        try:
            await page.wait_for_function(
                '''
                () => {
                    const images = Array.from(document.images);
                    return images.length === 0 || images.every(img => img.complete);
                }
                ''',
                timeout=5000
            )
        except PlaywrightTimeout:
            pass

        # Step 9: Take full-page screenshot
        screenshot_bytes = await page.screenshot(full_page=True)
        img = Image.open(io.BytesIO(screenshot_bytes))

        # Restore original viewport
        await page.set_viewport_size({'width': viewport_width, 'height': viewport_height})

        return img

    async def screenshot_page(self, page, url: str) -> tuple[str, str]:
        """
        Take a screenshot of the current page.

        Args:
            page: Playwright page object
            url: The URL being captured

        Returns:
            Tuple of (screenshot_path, page_title)
        """
        # Get page title
        title = await page.title()

        # Calculate save path
        relative_path = url_to_filepath(url, self.base_url)
        full_path = Config.SCREENSHOTS_DIR / relative_path

        # Ensure parent directories exist
        full_path.parent.mkdir(parents=True, exist_ok=True)

        if Config.USE_VIEWPORT_STITCHING:
            # Use viewport stitching for better capture of virtualized content
            stitched_image = await self.capture_viewport_stitched(page)
            stitched_image.save(str(full_path), 'PNG', optimize=True)
        else:
            # Use standard full-page screenshot
            await page.screenshot(
                path=str(full_path),
                full_page=Config.FULL_PAGE
            )

        # Return path relative to output directory (for HTML)
        return str(Path("screenshots") / relative_path), title
    
    async def crawl_page(self, page, url: str):
        """
        Process a single page: load, screenshot, extract links.
        
        Args:
            page: Playwright page object
            url: The URL to crawl
        """
        print(f"  Crawling: {url}")
        
        try:
            # Navigate to the page - use 'load' to wait for resources
            await page.goto(url, wait_until='load', timeout=Config.TIMEOUT)

            # Additional wait for JavaScript-rendered content
            await page.wait_for_timeout(Config.WAIT_AFTER_LOAD)

            # Dismiss cookie consent banners and popups
            try:
                # Common cookie banner button selectors
                cookie_selectors = [
                    'button:has-text("Accept All")',
                    'button:has-text("Accept")',
                    'button:has-text("Accept Cookies")',
                    '[data-testid="cookie-accept"]',
                    '.cookie-consent button',
                    '#onetrust-accept-btn-handler',
                ]
                for selector in cookie_selectors:
                    button = page.locator(selector).first
                    if await button.is_visible(timeout=1000):
                        await button.click()
                        await page.wait_for_timeout(500)
                        print(f"    Dismissed cookie banner")
                        break
            except:
                pass

            # Dismiss modal popups (email signups, notifications, etc.)
            try:
                modal_close_selectors = [
                    'button[aria-label="Close"]',
                    'button[aria-label="close"]',
                    '.modal-close',
                    '.popup-close',
                    '[data-dismiss="modal"]',
                    'button:has-text("No thanks")',
                    'button:has-text("Close")',
                    '.close-button',
                ]
                for selector in modal_close_selectors:
                    button = page.locator(selector).first
                    if await button.is_visible(timeout=500):
                        await button.click()
                        await page.wait_for_timeout(300)
                        print(f"    Dismissed popup modal")
                        break
                # Also try pressing Escape to close modals
                await page.keyboard.press('Escape')
                await page.wait_for_timeout(300)
            except:
                pass

            # Scroll through page to trigger lazy-loaded content
            # Skip if using viewport stitching (stitching handles its own scrolling)
            if not Config.USE_VIEWPORT_STITCHING:
                if Config.PROGRESSIVE_SCROLL:
                    await self.progressive_scroll(page)
                else:
                    # Fallback: simple scroll to bottom and back
                    await page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                    await page.wait_for_timeout(Config.WAIT_AFTER_SCROLL)
                    await page.evaluate('window.scrollTo(0, 0)')
                    await page.wait_for_timeout(300)

                # Wait for images to finish loading
                await self.wait_for_images(page)

                # Final stabilization - let any late-loading content settle
                await page.wait_for_timeout(500)

            # Take screenshot
            screenshot_path, title = await self.screenshot_page(page, url)
            
            # Record in sitemap
            self.sitemap.add_page(url, title, screenshot_path)
            
            # Extract links for further crawling
            new_links = await self.extract_links(page, url)
            self.queue.extend(new_links)
            
            print(f"    ✓ Captured: {title or '(no title)'}")
            print(f"    Found {len(new_links)} new links")
            
        except PlaywrightTimeout:
            print(f"    ✗ Timeout loading page")
        except Exception as e:
            print(f"    ✗ Error: {e}")
    
    async def run(self):
        """
        Main entry point - runs the full crawl with parallel processing.
        """
        print(f"\n{'='*60}")
        print(f"Website Screenshot Crawler")
        print(f"{'='*60}")
        print(f"Target: {self.base_url}")
        print(f"Max pages: {Config.MAX_PAGES}")
        print(f"Concurrency: {Config.MAX_CONCURRENT_PAGES} pages")
        print(f"Output: {Config.OUTPUT_DIR.absolute()}")
        print(f"{'='*60}\n")

        # Track crawl statistics
        self.pages_crawled = 0
        self.lock = asyncio.Lock()  # For thread-safe counter updates

        async with async_playwright() as playwright:
            # Launch browser
            browser = await playwright.chromium.launch(headless=True)

            # Create browser contexts for parallel crawling
            # Each context is isolated, preventing cross-contamination
            contexts = []
            for _ in range(Config.BROWSER_CONTEXTS):
                context = await browser.new_context(
                    viewport={
                        'width': Config.VIEWPORT_WIDTH,
                        'height': Config.VIEWPORT_HEIGHT
                    }
                )
                contexts.append(context)

            # Semaphore to limit concurrent crawls
            semaphore = asyncio.Semaphore(Config.MAX_CONCURRENT_PAGES)
            context_index = [0]  # Use list for mutable reference in closure

            async def crawl_worker(url):
                """Worker that creates a fresh page for each URL to avoid state contamination."""
                async with semaphore:
                    # Get a context (round-robin)
                    ctx = contexts[context_index[0] % len(contexts)]
                    context_index[0] += 1

                    # Create a fresh page for this crawl
                    page = await ctx.new_page()
                    try:
                        await self.crawl_page(page, url)
                    finally:
                        # Close the page to free resources and clear state
                        await page.close()

                    await asyncio.sleep(Config.DELAY_BETWEEN_PAGES)

            # Process queue with parallel workers
            active_tasks = []

            while (self.queue or active_tasks) and self.pages_crawled < Config.MAX_PAGES:
                # Start new tasks for available URLs
                while self.queue and len(active_tasks) < Config.MAX_CONCURRENT_PAGES and self.pages_crawled < Config.MAX_PAGES:
                    url = self.queue.pop(0)

                    # Skip if already visited
                    if url in self.visited:
                        continue

                    # Mark as visited
                    self.visited.add(url)

                    # Create task with fresh page
                    task = asyncio.create_task(crawl_worker(url))
                    active_tasks.append(task)

                    async with self.lock:
                        self.pages_crawled += 1

                # Wait for at least one task to complete
                if active_tasks:
                    _, pending = await asyncio.wait(
                        active_tasks,
                        return_when=asyncio.FIRST_COMPLETED
                    )
                    active_tasks = list(pending)

            # Wait for remaining tasks
            if active_tasks:
                await asyncio.gather(*active_tasks)

            # Cleanup
            for context in contexts:
                await context.close()
            await browser.close()
        
        # Generate outputs
        print(f"\n{'='*60}")
        print("Generating outputs...")
        print(f"{'='*60}\n")
        
        # Save JSON sitemap
        json_path = Config.OUTPUT_DIR / "sitemap.json"
        json_path.write_text(self.sitemap.to_json())
        print(f"✓ Sitemap JSON: {json_path}")
        
        # Save HTML viewer
        html_path = Config.OUTPUT_DIR / "index.html"
        html_path.write_text(self.sitemap.to_html(self.base_url))
        print(f"✓ HTML viewer: {html_path}")
        
        print(f"\n{'='*60}")
        print(f"Done! Crawled {self.pages_crawled} pages.")
        print(f"Open {html_path.absolute()} to browse screenshots.")
        print(f"{'='*60}\n")


# =============================================================================
# ENTRY POINT
# =============================================================================

if __name__ == "__main__":
    """
    Run the crawler when this script is executed directly.
    
    Usage:
        python crawler.py
    
    Or modify Config.BASE_URL and other settings above.
    """
    asyncio.run(WebsiteCrawler(Config.BASE_URL).run())
