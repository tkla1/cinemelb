"""Search defaults to upcoming screenings; history is opt-in (AC-055, AC-056).

Run: uv run python tests/ui/search_history.py
"""

from __future__ import annotations

import copy
import json

from playwright.sync_api import sync_playwright

from harness import check, load_bundle, open_all_lazy, report, serve


PAST_DATE = "2026-12-20"
PAST_KEY = "pastonly-dune"
MIXED_KEY = "mixed-dune"


def make_fixture() -> dict:
    bundle = copy.deepcopy(load_bundle())
    films = bundle["films"]
    template = next(f for f in films if "dune" in f[1].lower())
    template_row = next(r for r in bundle["screenings"]
                        if r[1] == films.index(template))

    dates = [PAST_DATE] + list(bundle["dates"])
    screenings = []
    for row in bundle["screenings"]:
        row = list(row)
        row[0] += 1
        screenings.append(row)

    past_idx = len(films)
    past_film = copy.deepcopy(template)
    past_film[0] = PAST_KEY
    past_film[1] = "Pastonly Dune"
    films.append(past_film)

    mixed_idx = len(films)
    mixed_film = copy.deepcopy(template)
    mixed_film[0] = MIXED_KEY
    mixed_film[1] = "Mixed Dune"
    films.append(mixed_film)

    # Past-only film: one screening on the prepended historical day, no ticket.
    past_row = copy.deepcopy(template_row)
    past_row[0] = 0
    past_row[1] = past_idx
    past_row[2] = 20 * 60
    if len(past_row) > 7:
        past_row[7] = -1
    screenings.append(past_row)

    # Mixed film: one future screening (last day) and one past screening.
    future_row = copy.deepcopy(template_row)
    future_row[0] = len(dates) - 1
    future_row[1] = mixed_idx
    future_row[2] = 20 * 60
    screenings.append(future_row)

    mixed_past = copy.deepcopy(past_row)
    mixed_past[1] = mixed_idx
    screenings.append(mixed_past)

    bundle["dates"] = dates
    bundle["films"] = films
    bundle["screenings"] = screenings
    return bundle


def main() -> int:
    fixture = make_fixture()
    body = json.dumps(fixture)
    server, base = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.route("**/data/bundle.json*",
                       lambda route: route.fulfill(status=200,
                                                   content_type="application/json",
                                                   body=body))

            # Suggestion popup: upcoming-only by default.
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            page.fill("#q", "dune")
            page.wait_for_selector("#suggest:not([hidden]) .sug")
            suggest = page.evaluate(
                "() => [...document.querySelectorAll('#suggest .sug')]"
                ".map(el => el.textContent.trim())")
            check(any("Mixed Dune" in t for t in suggest),
                  "upcoming film with a past screening stays in suggestions")
            check(not any("Pastonly Dune" in t for t in suggest),
                  "past-only film is absent from default suggestions")

            # Default search page excludes the past-only film and shows toggle.
            page.goto(base + "#/search/dune", wait_until="networkidle")
            page.wait_for_selector(".poster-grid .tile")
            default_state = page.evaluate(
                "() => ({titles: [...document.querySelectorAll('.poster-grid .tile-title')]"
                "   .map(el => el.textContent.trim()),"
                " toggle: document.querySelector('[data-search-history]')?."
                "   getAttribute('aria-pressed'),"
                " count: document.querySelector('.search-head .count')?.textContent || ''})")
            check(any(t == "Mixed Dune" for t in default_state["titles"]),
                  "default search includes films with upcoming screenings")
            check("Pastonly Dune" not in default_state["titles"],
                  "default search excludes a film with no upcoming screenings")
            check(default_state["toggle"] == "false",
                  f"history toggle exists, off by default ({default_state['toggle']})")
            check("including past" not in default_state["count"],
                  f"default count does not claim history ({default_state['count']!r})")

            # Turning history on adds the past-only film and links with history.
            page.click("[data-search-history]")
            page.wait_for_function("location.hash === '#/search/dune?history=1'")
            page.wait_for_function(
                "document.querySelector('[data-search-history]')"
                "?.getAttribute('aria-pressed') === 'true'")
            page.wait_for_selector(".poster-grid .tile")
            history_state = page.evaluate(
                "() => ({titles: [...document.querySelectorAll('.poster-grid .tile-title')]"
                "   .map(el => el.textContent.trim()),"
                " pastTile: (() => { const a = [...document.querySelectorAll('.poster-grid .tile')]"
                "   .find(el => el.querySelector('.tile-title')?.textContent.trim() === 'Pastonly Dune');"
                "   return a ? {href: a.getAttribute('href'), text: a.textContent} : null; })(),"
                " toggle: document.querySelector('[data-search-history]')?."
                "   getAttribute('aria-pressed'),"
                " count: document.querySelector('.search-head .count')?.textContent || ''})")
            check("Pastonly Dune" in history_state["titles"],
                  "history search includes the past-only film")
            check(history_state["toggle"] == "true",
                  "history toggle reflects the route state")
            check("including past screenings" in history_state["count"],
                  f"history count names the history scope ({history_state['count']!r})")
            tile = history_state["pastTile"]
            check(tile is not None and "?history=1" in tile["href"],
                  "history tile links to the film with history")
            check(tile is not None and "past" in tile["text"].lower(),
                  f"history tile names past screenings ({tile and tile['text']!r})")

            # Direct film page: past-only film always shows its past screening.
            page.goto(base + "#/film/" + PAST_KEY, wait_until="networkidle")
            page.wait_for_selector(".film-hero")
            open_all_lazy(page)
            past_only = page.evaluate(
                "() => ({head: document.querySelector('.history-head h2')?.textContent || '',"
                " note: document.querySelector('.history-note')?.textContent || '',"
                " sections: [...document.querySelectorAll('.section-head h2')]"
                "   .map(el => el.textContent.trim()),"
                " pastRows: [...document.querySelectorAll('.session.is-past')]"
                "   .map(el => el.textContent.trim()),"
                " links: document.querySelectorAll('a.session').length,"
                " empty: document.querySelector('.empty h2')?.textContent || ''})")
            check(past_only["head"] == "Past screenings",
                  f"past-only film has a Past screenings section ({past_only['head']!r})")
            check("Historical screenings" in past_only["note"] and
                  "Tickets are closed" in past_only["note"],
                  "past section explains tickets are closed")
            check(len(past_only["pastRows"]) == 1 and "Past" in past_only["pastRows"][0],
                  f"past session row is marked Past ({past_only['pastRows']})")
            check(past_only["links"] == 0,
                  "past rows have no ticket links")
            check(not past_only["empty"],
                  f"past-only film no longer says no sessions left ({past_only['empty']!r})")

            # Mixed film: history hidden by default, shown with ?history=1.
            page.goto(base + "#/film/" + MIXED_KEY, wait_until="networkidle")
            page.wait_for_selector(".film-hero")
            mixed_default = page.evaluate(
                "() => ({head: document.querySelector('.history-head h2')?.textContent || '',"
                " rows: document.querySelectorAll('.session.is-past').length})")
            check(not mixed_default["head"] and mixed_default["rows"] == 0,
                  "film with upcoming sessions hides history by default")
            page.goto(base + "#/film/" + MIXED_KEY + "?history=1",
                      wait_until="networkidle")
            page.wait_for_selector(".film-hero")
            open_all_lazy(page)
            mixed_history = page.evaluate(
                "() => ({head: document.querySelector('.history-head h2')?.textContent || '',"
                " rows: document.querySelectorAll('.session.is-past').length,"
                " links: document.querySelectorAll('a.session').length})")
            check(mixed_history["head"] == "Past screenings" and
                  mixed_history["rows"] == 1,
                  "history flag shows past rows alongside upcoming sessions")
            check(mixed_history["links"] >= 1,
                  "upcoming sessions still have ticket links when history is on")

            # A query that matches only the past-only film: popup explains and
            # Enter opens the search page, where the toggle reveals it.
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            page.fill("#q", "pastonly")
            page.wait_for_selector("#suggest:not([hidden]) .sug-empty")
            empty_suggest = page.locator("#suggest .sug-empty").text_content() or ""
            check(empty_suggest.startswith("No upcoming screenings match") and
                  "press Enter for past screenings" in empty_suggest,
                  f"historical-only suggestion explains the history option ({empty_suggest!r})")
            page.press("#q", "Enter")
            page.wait_for_function("location.hash.startsWith('#/search/pastonly')")
            page.wait_for_selector(".empty")
            zero = page.evaluate(
                "() => ({h2: document.querySelector('.empty h2')?.textContent || '',"
                " body: document.querySelector('.empty p')?.textContent || '',"
                " toggle: !!document.querySelector('[data-search-history]')})")
            check("No upcoming screenings match" in zero["h2"] and
                  "past screenings" in zero["body"] and zero["toggle"],
                  f"zero-upcoming search points to the history toggle ({zero['h2']!r})")
            page.click("[data-search-history]")
            page.wait_for_function(
                "document.querySelector('[data-search-history]')"
                "?.getAttribute('aria-pressed') === 'true'")
            page.wait_for_selector(".poster-grid .tile")
            check(page.locator(".poster-grid .tile-title").first.text_content() == "Pastonly Dune",
                  "toggle reveals the historical-only film")

            browser.close()
    finally:
        server.shutdown()
    return report()


if __name__ == "__main__":
    raise SystemExit(main())
