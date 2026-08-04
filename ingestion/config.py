"""
Tracked items for v1. Keep this list short and specific — vague terms
("toys", "gadgets") won't give clean signal on Google Trends or YouTube search.
Prefer the kind of specific phrase a buyer would actually search.

Edit this list directly; there's no admin UI for v1 (single user, by design).
"""

TRACKED_ITEMS = [
    "fidget slug toy",
    "mini heat press",
    "led magnetic building tiles",
    "capybara plush",
    "stretchy sensory toy",
    "mini projector kids",
    "digital pet toy",
    "glow in the dark slime kit",
    "mini claw machine",
    "smart water bottle kids",
]

# Which sources to run, in order. Comment out ones you haven't set up keys for yet.
ACTIVE_SOURCES = [
    "mock",           # always safe to run, no keys needed
    # "google_trends",
    # "youtube",
]
