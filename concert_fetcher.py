#!/usr/bin/env python3
"""
concert_fetcher.py
──────────────────
Fetches upcoming electronic, indie, and rap concerts across four California
cities from the Ticketmaster Discovery API, then generates a self-contained
HTML file with city + genre filter tabs.

Cities:  San Francisco · Santa Cruz · San Jose · San Diego
Genres:  Electronic (house, electronic) · Indie (indie, indie pop, indie electronic) · Rap (rap, hip hop)

Usage:
    python concert_fetcher.py

Requirements:
    pip install requests python-dotenv

Setup:
    Create a .env file next to this script with:
        TICKETMASTER_API_KEY=your_consumer_key_here
    Get a free key at: https://developer.ticketmaster.com/
"""

import os
import html as html_lib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

# ── Load environment variables from .env ──────────────────────────────────────
load_dotenv()

# ── Configuration ─────────────────────────────────────────────────────────────

API_KEY  = os.getenv("TICKETMASTER_API_KEY")
BASE_URL = "https://app.ticketmaster.com/discovery/v2"

# Each genre maps to a list of search keywords.
# Events are tagged with the genre label based on which group found them.
# Deduplication means a given event only gets one genre tag (first match wins).
GENRE_KEYWORDS = [
    {
        "genre":    "Electronic",
        "keywords": ["house music", "electronic"],
    },
    {
        "genre":    "Indie",
        "keywords": ["indie", "indie pop", "indie electronic"],
    },
    {
        "genre":    "Rap",
        "keywords": ["rap", "hip hop"],
    },
]

# Cities to search
CITIES = [
    {"name": "San Francisco", "city": "San Francisco", "stateCode": "CA"},
    {"name": "Santa Cruz",    "city": "Santa Cruz",    "stateCode": "CA"},
    {"name": "San Jose",      "city": "San Jose",      "stateCode": "CA"},
    {"name": "San Diego",     "city": "San Diego",     "stateCode": "CA"},
]

# How far out (in days) to look for events
DAYS_AHEAD = 60

# Max results per API call (Ticketmaster allows up to 200 per page)
PAGE_SIZE = 50

# Output files (written next to this script)
SCRIPT_DIR    = Path(__file__).parent
OUTPUT_HTML   = SCRIPT_DIR / "concerts.html"
TIMESTAMP_TXT = SCRIPT_DIR / "last_updated.txt"


# ── API helpers ───────────────────────────────────────────────────────────────

def build_date_range() -> tuple[str, str]:
    """Return (start, end) as ISO 8601 UTC strings for today → DAYS_AHEAD."""
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=DAYS_AHEAD)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return now.strftime(fmt), end.strftime(fmt)


def fetch_events_for(keyword: str, city: dict) -> list:
    """
    Call the Ticketmaster Discovery API for one keyword + city combo.
    Returns a list of raw event dicts (empty list on error).
    """
    start_str, end_str = build_date_range()

    params = {
        "apikey":             API_KEY,
        "keyword":            keyword,
        "city":               city["city"],
        "stateCode":          city["stateCode"],
        "countryCode":        "US",
        "classificationName": "music",
        "startDateTime":      start_str,
        "endDateTime":        end_str,
        "size":               PAGE_SIZE,
        "sort":               "date,asc",
        "locale":             "*",
    }

    print(f"  → '{keyword}' in {city['name']} ...", end=" ", flush=True)

    try:
        resp = requests.get(f"{BASE_URL}/events.json", params=params, timeout=30)
        resp.raise_for_status()
        events = (resp.json().get("_embedded") or {}).get("events") or []
        print(f"{len(events)} found")
        return events

    except requests.exceptions.HTTPError as exc:
        print(f"HTTP {exc.response.status_code}")
        print(f"     {exc.response.text[:300]}")
        return []

    except requests.exceptions.RequestException as exc:
        print(f"failed: {exc}")
        return []


def fetch_all_events() -> list:
    """
    Run every city × genre × keyword combination.
    Deduplicates by event ID (first match wins — sets the genre tag).
    Returns all events sorted chronologically.
    """
    seen_ids:   set  = set()
    all_events: list = []

    for city in CITIES:
        print(f"\n{city['name']}:")
        for genre_config in GENRE_KEYWORDS:
            genre_name = genre_config["genre"]
            for keyword in genre_config["keywords"]:
                raw_events = fetch_events_for(keyword, city)
                for event in raw_events:
                    event_id = event.get("id")
                    if not event_id or event_id in seen_ids:
                        continue
                    seen_ids.add(event_id)
                    event["_city"]  = city["name"]
                    event["_genre"] = genre_name
                    all_events.append(event)

    # Sort by local start date
    all_events.sort(key=lambda e: (
        e.get("dates", {}).get("start", {}).get("localDate", "")
    ))

    print(f"\n  {len(all_events)} unique events total.")
    return all_events


# ── Event parsing ─────────────────────────────────────────────────────────────

def format_date_time(event: dict) -> tuple[str, str]:
    """Parse Ticketmaster date/time fields into human-readable strings."""
    start      = event.get("dates", {}).get("start", {})
    local_date = start.get("localDate", "")
    local_time = start.get("localTime", "")

    date_str = "Date TBA"
    if local_date:
        try:
            dt       = datetime.strptime(local_date, "%Y-%m-%d")
            date_str = dt.strftime(f"%a, %b {dt.day}")
        except ValueError:
            date_str = local_date

    time_str = ""
    if local_time:
        try:
            t        = datetime.strptime(local_time, "%H:%M:%S")
            hour     = t.strftime("%I").lstrip("0") or "12"
            time_str = f"{hour}:{t.strftime('%M %p')}"
        except ValueError:
            pass

    return date_str, time_str


def parse_price(event: dict) -> str:
    """Extract a human-readable price string from a Ticketmaster event."""
    price_ranges = event.get("priceRanges")
    if not price_ranges:
        return "See tickets"
    low = price_ranges[0].get("min")
    if low is not None:
        low_str = f"{int(low)}" if low == int(low) else f"{low:.2f}"
        return f"From ${low_str}"
    return "See tickets"


def parse_event(event: dict) -> dict:
    """Flatten a raw Ticketmaster event into the fields used by the HTML."""
    date_str, time_str = format_date_time(event)
    venues     = (event.get("_embedded") or {}).get("venues") or [{}]
    venue      = venues[0]
    venue_name = venue.get("name") or "Venue TBA"
    city       = event.get("_city")  or (venue.get("city") or {}).get("name", "")
    genre      = event.get("_genre") or "Other"

    return {
        "name":  event.get("name") or "Unnamed Event",
        "date":  date_str,
        "time":  time_str,
        "venue": venue_name,
        "city":  city,
        "genre": genre,
        "price": parse_price(event),
        "url":   event.get("url") or "#",
    }


# ── HTML generation ───────────────────────────────────────────────────────────

def make_card(ev: dict) -> str:
    """Render one event as an HTML card with data attributes for JS filtering."""
    p = parse_event(ev)

    name  = html_lib.escape(p["name"])
    venue = html_lib.escape(p["venue"])
    city  = html_lib.escape(p["city"])
    genre = html_lib.escape(p["genre"])
    price = html_lib.escape(p["price"])
    date  = html_lib.escape(p["date"])
    time  = html_lib.escape(p["time"])
    url   = html_lib.escape(p["url"])

    time_span = (
        f'<span class="sep">·</span><span class="time">{time}</span>'
        if time else ""
    )

    # data-city and data-genre drive the JavaScript filter logic
    return f"""
        <div class="card" data-city="{city}" data-genre="{genre}">
            <div class="card-meta">
                <span class="city-tag">{city}</span>
                <span class="genre-tag">{genre}</span>
                <span class="venue">{venue}</span>
            </div>
            <h2 class="event-name">{name}</h2>
            <div class="card-footer">
                <div class="event-info">
                    <span class="date">{date}</span>
                    {time_span}
                    <span class="sep">·</span>
                    <span class="price">{price}</span>
                </div>
                <a class="tickets-link" href="{url}" target="_blank" rel="noopener noreferrer">Tickets →</a>
            </div>
        </div>"""


def generate_html(events: list) -> str:
    """Build the full self-contained HTML document with filter tabs."""

    now         = datetime.now()
    updated_str = now.strftime(f"%B {now.day}, %Y at %I:%M %p").replace(" 0", " ")

    # Per-city counts for the stats row
    city_counts = {}
    for city in CITIES:
        n = sum(1 for e in events if e.get("_city") == city["name"])
        city_counts[city["name"]] = n

    cards_html = "\n".join(make_card(e) for e in events) if events else ""

    city_names  = [c["name"]              for c in CITIES]
    genre_names = [g["genre"]             for g in GENRE_KEYWORDS]

    # Build city tab buttons
    city_tabs = '\n                    '.join(
        f'<button class="tab" data-filter="{html_lib.escape(c)}">{html_lib.escape(c)}</button>'
        for c in city_names
    )

    # Build genre tab buttons
    genre_tabs = '\n                    '.join(
        f'<button class="tab" data-filter="{html_lib.escape(g)}">{html_lib.escape(g)}</button>'
        for g in genre_names
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CA Electronic Music — Upcoming Shows</title>
    <style>
        /* ── Reset ──────────────────────────────────────── */
        *, *::before, *::after {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        /* ── Design tokens ──────────────────────────────── */
        :root {{
            --bg:           #000000;
            --surface:      #0c0c0c;
            --border:       #1c1c1c;
            --text:         #e8e8e8;
            --text-bright:  #ffffff;
            --muted:        #888888;
            --subtle:       #666666;
            --heading:      #ffffff;
            --tab-active:   #ffffff;
            --tab-inactive: #777777;
            --link:         #c0c0c0;
            --link-hover:   #ffffff;
            --font:         Georgia, 'Times New Roman', Times, serif;
        }}

        /* ── Base ───────────────────────────────────────── */
        html, body {{
            background: var(--bg);
            color: var(--text);
            font-family: var(--font);
            font-size: 17px;
            line-height: 1.65;
            -webkit-font-smoothing: antialiased;
        }}

        /* ── Layout ─────────────────────────────────────── */
        .container {{
            max-width: 700px;
            margin: 0 auto;
            padding: 52px 24px 88px;
        }}

        /* ── Header ─────────────────────────────────────── */
        header {{
            margin-bottom: 36px;
            padding-bottom: 28px;
            border-bottom: 1px solid var(--border);
        }}

        .eyebrow {{
            font-size: 13px;
            letter-spacing: 0.16em;
            text-transform: uppercase;
            color: var(--muted);
            margin-bottom: 14px;
        }}

        h1 {{
            font-size: 30px;
            font-weight: normal;
            color: var(--heading);
            letter-spacing: -0.01em;
            margin-bottom: 6px;
        }}

        .subtitle {{
            font-size: 15px;
            color: var(--muted);
            font-style: italic;
        }}

        /* ── Stats row ──────────────────────────────────── */
        .stats {{
            display: flex;
            flex-wrap: wrap;
            gap: 4px 20px;
            margin-top: 16px;
            font-size: 14px;
            color: var(--muted);
        }}

        .stats strong {{ color: var(--text); }}

        /* ── Filter bar ─────────────────────────────────── */
        .filter-bar {{
            margin-bottom: 36px;
            display: flex;
            flex-direction: column;
            gap: 14px;
        }}

        .filter-group {{
            display: flex;
            align-items: baseline;
            gap: 14px;
            flex-wrap: wrap;
        }}

        .filter-label {{
            font-size: 12px;
            letter-spacing: 0.14em;
            text-transform: uppercase;
            color: var(--muted);
            min-width: 38px;
            flex-shrink: 0;
        }}

        .tabs {{
            display: flex;
            flex-wrap: wrap;
            gap: 0;
        }}

        .tab {{
            background: none;
            border: none;
            cursor: pointer;
            font-family: var(--font);
            font-size: 15px;
            color: var(--tab-inactive);
            padding: 4px 14px 4px 0;
            margin-right: 2px;
            border-bottom: 1px solid transparent;
            transition: color 0.12s, border-color 0.12s;
            letter-spacing: 0.01em;
        }}

        .tab:hover {{
            color: var(--text-bright);
        }}

        .tab.active {{
            color: var(--tab-active);
            border-bottom-color: var(--tab-active);
        }}

        /* ── Card list ──────────────────────────────────── */
        .card-list {{
            display: flex;
            flex-direction: column;
        }}

        /* ── Individual card ────────────────────────────── */
        .card {{
            padding: 22px 0;
            border-bottom: 1px solid var(--border);
        }}

        .card:first-child {{
            border-top: 1px solid var(--border);
        }}

        /* City badge · genre badge · venue */
        .card-meta {{
            display: flex;
            align-items: center;
            gap: 6px;
            margin-bottom: 7px;
            min-width: 0;
        }}

        .city-tag,
        .genre-tag {{
            flex-shrink: 0;
            font-size: 11px;
            letter-spacing: 0.12em;
            text-transform: uppercase;
            color: var(--muted);
            background: var(--surface);
            border: 1px solid var(--border);
            padding: 2px 5px;
            border-radius: 1px;
        }}

        .venue {{
            font-size: 14px;
            font-style: italic;
            color: var(--subtle);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* Event title */
        .event-name {{
            font-size: 19px;
            font-weight: normal;
            color: var(--text-bright);
            line-height: 1.35;
            margin-bottom: 12px;
        }}

        /* Footer row */
        .card-footer {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 16px;
        }}

        .event-info {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 7px;
            font-size: 14px;
            color: var(--muted);
        }}

        .date  {{ color: var(--text); }}
        .sep   {{ color: var(--border); }}
        .price {{ color: var(--muted); }}

        /* ── Tickets link ───────────────────────────────── */
        .tickets-link {{
            flex-shrink: 0;
            font-size: 14px;
            letter-spacing: 0.04em;
            color: var(--link);
            text-decoration: none;
            border-bottom: 1px solid var(--subtle);
            padding-bottom: 1px;
            transition: color 0.12s, border-color 0.12s;
        }}

        .tickets-link:hover {{
            color: var(--link-hover);
            border-color: var(--link-hover);
        }}

        /* ── Empty / no-results state ───────────────────── */
        .no-results {{
            display: none;
            padding: 44px 0;
            font-size: 15px;
            font-style: italic;
            color: var(--muted);
            border-top: 1px solid var(--border);
            border-bottom: 1px solid var(--border);
        }}

        /* ── Footer ─────────────────────────────────────── */
        footer {{
            margin-top: 48px;
            padding-top: 22px;
            border-top: 1px solid var(--border);
            font-size: 13px;
            font-style: italic;
            color: var(--muted);
            line-height: 1.9;
        }}

        /* ── Responsive ─────────────────────────────────── */
        @media (max-width: 500px) {{
            .container   {{ padding: 32px 16px 64px; }}
            h1           {{ font-size: 22px; }}
            .card-footer {{ flex-direction: column; align-items: flex-start; gap: 10px; }}
            .filter-group {{ flex-direction: column; gap: 8px; }}
        }}
    </style>
</head>
<body>
    <div class="container">

        <header>
            <p class="eyebrow">California // Live Music</p>
            <h1>Upcoming Shows</h1>
            <p class="subtitle">Electronic · Indie · Rap — SF, Santa Cruz, San Jose, San Diego</p>
            <div class="stats">
                <span><strong id="event-count">{len(events)}</strong> events</span>
                {''.join(f'<span>{c["name"].split()[1] if len(c["name"].split()) > 1 else c["name"]} <strong>{city_counts[c["name"]]}</strong></span>' for c in CITIES)}
                <span>Next {DAYS_AHEAD} days</span>
            </div>
        </header>

        <!-- ── Filter tabs ──────────────────────────── -->
        <nav class="filter-bar" aria-label="Filter events">

            <div class="filter-group">
                <span class="filter-label">City</span>
                <div class="tabs" id="city-tabs" role="tablist">
                    <button class="tab active" data-filter="all">All</button>
                    {city_tabs}
                </div>
            </div>

            <div class="filter-group">
                <span class="filter-label">Genre</span>
                <div class="tabs" id="genre-tabs" role="tablist">
                    <button class="tab active" data-filter="all">All</button>
                    {genre_tabs}
                </div>
            </div>

        </nav>

        <!-- ── Event cards ──────────────────────────── -->
        <main class="card-list" id="card-list">
{cards_html}
        </main>

        <p class="no-results" id="no-results">No events match this filter combination.</p>

        <footer>
            <div>Last updated: {updated_str}</div>
            <div>Source: Ticketmaster Discovery API · Refreshes monthly on the 1st</div>
        </footer>

    </div>

    <script>
    (function () {{
        var activeCity  = 'all';
        var activeGenre = 'all';
        var countEl     = document.getElementById('event-count');
        var noResults   = document.getElementById('no-results');
        var cards       = document.querySelectorAll('.card');

        // Show/hide cards based on both active filters
        function filterCards() {{
            var visible = 0;

            cards.forEach(function (card) {{
                var cityMatch  = activeCity  === 'all' || card.dataset.city  === activeCity;
                var genreMatch = activeGenre === 'all' || card.dataset.genre === activeGenre;

                if (cityMatch && genreMatch) {{
                    card.style.display = '';
                    visible++;
                }} else {{
                    card.style.display = 'none';
                }}
            }});

            // Update the event count in the stats row
            countEl.textContent = visible;

            // Show "no results" message if nothing matches
            noResults.style.display = visible === 0 ? 'block' : 'none';
        }}

        // Wire up a tab group: clicking a tab sets it active and re-filters
        function setupTabs(groupId, onSelect) {{
            var group = document.getElementById(groupId);
            if (!group) return;

            group.addEventListener('click', function (e) {{
                var tab = e.target.closest('.tab');
                if (!tab) return;

                // Toggle active class
                group.querySelectorAll('.tab').forEach(function (t) {{
                    t.classList.remove('active');
                }});
                tab.classList.add('active');

                onSelect(tab.dataset.filter);
                filterCards();
            }});
        }}

        setupTabs('city-tabs',  function (val) {{ activeCity  = val; }});
        setupTabs('genre-tabs', function (val) {{ activeGenre = val; }});

    }})();
    </script>

</body>
</html>"""


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    print("CA Electronic Music — Concert Fetcher")
    print("=" * 40)

    if not API_KEY:
        print("\nERROR: TICKETMASTER_API_KEY is not set.")
        print("  Get a free key at https://developer.ticketmaster.com/")
        print("  Then add it to your .env file as TICKETMASTER_API_KEY=...")
        return

    # ── Fetch ──────────────────────────────────────────────────────────────────
    print("\nFetching events from Ticketmaster...")
    events = fetch_all_events()

    # ── Generate HTML ──────────────────────────────────────────────────────────
    print("\nGenerating HTML...")
    html_content = generate_html(events)

    OUTPUT_HTML.write_text(html_content, encoding="utf-8")
    print(f"  Written → {OUTPUT_HTML.resolve()}")

    # ── Write timestamp file ───────────────────────────────────────────────────
    now = datetime.now()
    city_lines = "\n".join(
        f"  {c['name']}: {sum(1 for e in events if e.get('_city') == c['name'])}"
        for c in CITIES
    )
    genre_lines = "\n".join(
        f"  {g['genre']}: {sum(1 for e in events if e.get('_genre') == g['genre'])}"
        for g in GENRE_KEYWORDS
    )
    TIMESTAMP_TXT.write_text(
        f"Last updated: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Total events: {len(events)}\n\n"
        f"By city:\n{city_lines}\n\n"
        f"By genre:\n{genre_lines}\n",
        encoding="utf-8",
    )
    print(f"  Written → {TIMESTAMP_TXT.resolve()}")

    print(f"\nDone! Open in your browser:")
    print(f"  open \"{OUTPUT_HTML.resolve()}\"")


if __name__ == "__main__":
    main()
