"""Combobox and search-surface checks. ARIA/DOM only.

Run: uv run python tests/ui/search.py
"""

from __future__ import annotations

import sys
from collections import defaultdict
from datetime import date, datetime, time
from urllib.parse import quote
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from harness import check, load_bundle, open_all_lazy, report, serve

OPTIONS_JS = r"""
() => {
  const input = document.getElementById('q');
  const box = document.getElementById('suggest');
  return {
    role: input.getAttribute('role'),
    expanded: input.getAttribute('aria-expanded'),
    controls: input.getAttribute('aria-controls'),
    autocomplete: input.getAttribute('aria-autocomplete'),
    listRole: box.getAttribute('role'),
    hidden: box.hidden,
    options: [...box.querySelectorAll('.sug')].map(el => ({
      tag: el.tagName, role: el.getAttribute('role'), id: el.id,
      selected: el.getAttribute('aria-selected'),
      key: el.getAttribute('data-key'),
      all: el.getAttribute('data-search-all'),
      text: el.textContent.trim()
    })),
    empty: box.querySelector('.sug-empty')?.textContent.trim() || ''
  };
}
"""


def open_suggest(page) -> None:
    page.fill("#q", "dune")
    page.wait_for_selector("#suggest:not([hidden]) .sug")


def main() -> int:
    bundle = load_bundle()
    server, base = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")

            # Combobox wiring and option semantics.
            open_suggest(page)
            state = page.evaluate(OPTIONS_JS)
            check(state["role"] == "combobox" and state["listRole"] == "listbox",
                  "input is a combobox and the popup is a listbox")
            check(state["expanded"] == "true" and state["controls"] == "suggest",
                  "expanded state and aria-controls are set")
            check(state["autocomplete"] == "list",
                  "aria-autocomplete is list")
            check(2 <= len(state["options"]) <= 7,
                  f"up to six quick hits and a See-all row ({len(state['options'])})")
            check(all(o["tag"] == "DIV" and o["role"] == "option"
                      for o in state["options"]),
                  "every suggestion is a non-interactive role=option row")
            check("See all" in state["options"][-1]["text"] and
                  bool(state["options"][-1]["all"]),
                  "last option opens the full result grid")

            # Arrow keys move aria-activedescendant without moving focus.
            page.press("#q", "ArrowDown")
            page.press("#q", "ArrowDown")
            moved = page.evaluate(
                "() => ({active: document.getElementById('q')"
                ".getAttribute('aria-activedescendant'),"
                " focus: document.activeElement.id,"
                " selected: [...document.querySelectorAll('#suggest .sug')]"
                ".map(el => el.getAttribute('aria-selected'))})")
            check(moved["active"] == state["options"][1]["id"] and moved["focus"] == "q",
                  f"Arrow Down moves the active option ({moved['active']})")
            check(moved["selected"].count("true") == 1 and moved["selected"][1] == "true",
                  f"exactly one option is selected ({moved['selected']})")

            # Escape closes, keeps the query and keeps focus in the input.
            page.press("#q", "Escape")
            closed = page.evaluate(OPTIONS_JS)
            kept = page.evaluate(
                "() => ({value: document.getElementById('q').value,"
                " focus: document.activeElement.id,"
                " active: document.getElementById('q').hasAttribute('aria-activedescendant')})")
            check(closed["hidden"] and closed["expanded"] == "false",
                  "Escape closes the popup")
            check(kept["value"] == "dune" and kept["focus"] == "q" and not kept["active"],
                  f"Escape keeps the query and focus ({kept})")

            # Enter on a highlighted film opens that film.
            open_suggest(page)
            page.press("#q", "ArrowDown")
            chosen = page.evaluate(
                "() => document.querySelector('#suggest .sug')"
                ".getAttribute('data-key')")
            page.press("#q", "Enter")
            page.wait_for_function("location.hash.startsWith('#/film/')")
            check(page.evaluate("() => location.hash") ==
                  "#/film/" + chosen,
                  f"Enter opens the highlighted film ({chosen})")

            # Enter on the See-all row opens the full grid.
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            open_suggest(page)
            items = page.locator("#suggest .sug").count()
            for _ in range(items):
                page.press("#q", "ArrowDown")
            page.press("#q", "Enter")
            page.wait_for_function("location.hash === '#/search/dune'")
            page.wait_for_function("document.title.startsWith('Search:')")
            check(page.evaluate("() => location.hash") == "#/search/dune",
                  "Enter on See all opens #/search/<q>")

            # No match: the popup says so and names the query.
            page.fill("#q", "zzzz")
            page.wait_for_function(
                "() => document.querySelector('#suggest .sug-empty')"
                "?.textContent.includes('zzzz')")
            none = page.evaluate(OPTIONS_JS)
            check(none["empty"].startswith("No films match"),
                  f"no-match popup names the query ({none['empty']!r})")
            check(not none["options"], "no-match popup has no options")

            # Search page: zero results names the query and offers browsing.
            page.goto(base + "#/search/zzzz", wait_until="networkidle")
            page.wait_for_selector(".empty")
            zero = page.evaluate(
                "() => ({h1: document.querySelector('h1')?.textContent || '',"
                " h2: document.querySelector('.empty h2')?.textContent || '',"
                " browse: document.querySelector('.empty a[href=\"#/\"]')?.textContent || ''})")
            check("zzzz" in zero["h1"] and "zzzz" in zero["h2"],
                  f"zero-result page names the query ({zero['h2']!r})")
            check(bool(zero["browse"]), "zero-result page offers a browse link")

            page.goto(base + "#/search/", wait_until="networkidle")
            page.wait_for_selector(".empty")
            empty = page.evaluate(
                "() => ({h2: document.querySelector('.empty h2')?.textContent || '',"
                " browse: document.querySelector('.empty a[href=\"#/\"]')?.textContent || ''})")
            check(empty["h2"] == "Search films or cinemas" and bool(empty["browse"]),
                  f"empty search invites browsing ({empty['h2']!r})")

            # Cinema search: an exact cinema name yields a cinema result with its
            # next-session count, distinct from the film grid.
            cinema_name = "IMAX Melbourne"
            check(any(c[0] == cinema_name for c in bundle["cinemas"]),
                  "fixture: IMAX Melbourne is in the cinema index")
            page.goto(base + "#/search/" + quote(cinema_name), wait_until="networkidle")
            page.wait_for_selector(".search-cinemas .cine-list .cine")
            cinema = page.evaluate(
                "() => ({h2: document.getElementById('search-cinemas-head')?.textContent || '',"
                " names: [...document.querySelectorAll('.search-cinemas .cine-name')]"
                "   .map(e => e.textContent.trim()),"
                " count: document.querySelector('.search-head .count')?.textContent || '',"
                " gap: (() => { const link = document.querySelector('.search-cinemas .cine-link');"
                "   const brand = link?.querySelector('.vn-brand')?.getBoundingClientRect();"
                "   const branch = link?.querySelector('.vn-branch')?.getBoundingClientRect();"
                "   return brand && branch ? Math.round((branch.left - brand.right) * 10) / 10 : -1; })(),"
                " list: document.querySelector('.search-cinemas ul.cine-list')?.tagName || ''})")
            check(cinema_name in cinema["names"], f"cinema name search lists the venue ({cinema['names']})")
            check(cinema["gap"] >= 1,
                  f"chain and branch keep a visible gap in search rows ({cinema['gap']}px)")
            check("cinema" in cinema["count"] and "film" in cinema["count"],
                  f"search count includes cinemas ({cinema['count']!r})")
            check(cinema["list"] == "UL" and "Cinemas" in cinema["h2"],
                  "cinema results use the cinema list group")

            # Cinema suggestion in the top bar: submitting a venue opens its
            # own page; the day rail then switches days inside that venue.
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            page.fill("#q", cinema_name)
            page.wait_for_selector("#suggest:not([hidden]) .sug[data-cinema]")
            sug = page.evaluate(
                "() => [...document.querySelectorAll('#suggest .sug[data-cinema]')]"
                ".map(el => ({cinema: el.getAttribute('data-cinema'),"
                " role: el.getAttribute('role'), text: el.textContent.trim()}))")
            check(any(s["cinema"] == cinema_name for s in sug) and
                  all(s["role"] == "option" for s in sug),
                  f"cinema name in the top bar suggests the venue ({sug})")
            page.press("#q", "ArrowDown")
            page.press("#q", "Enter")
            page.wait_for_function("location.hash.startsWith('#/cinema/')")
            page.wait_for_selector(".cinema-hero h1")
            opened = page.evaluate(
                "() => ({hash: location.hash,"
                " h1: document.querySelector('.cinema-hero h1')?.textContent.trim() || '',"
                " back: document.querySelector('.cinema-back')?.textContent.trim() || '',"
                " day: document.querySelector('#cinema-day-head')?.textContent.trim() || '',"
                " rail: [...document.querySelectorAll('#rail a.rail-day')]"
                "   .map(a => a.getAttribute('href')),"
                " active: document.querySelector('#rail a.rail-day.is-active')"
                "   ?.getAttribute('href') || ''})")
            check(opened["hash"] == "#/cinema/" + quote(cinema_name, safe="") and
                  opened["h1"] == cinema_name and bool(opened["back"]),
                  f"cinema suggestion opens the venue page ({opened['hash']}, {opened['h1']!r})")
            check(bool(opened["day"]) and len(opened["rail"]) >= 2 and
                  all(h.startswith("#/cinema/") for h in opened["rail"]) and
                  opened["active"].startswith("#/cinema/"),
                  f"the venue page keeps its own day rail ({len(opened['rail'])} days)")
            other = next((h for h in opened["rail"] if h != opened["active"]), "")
            if other:
                before = opened["day"]
                page.click(f'#rail a.rail-day[href="{other}"]')
                page.wait_for_selector(
                    f'#rail a.rail-day[href="{other}"][aria-current="date"] + .x, '
                    f'#rail a.rail-day[href="{other}"][aria-current="date"]')
                after = page.evaluate(
                    "() => ({h1: document.querySelector('.cinema-hero h1')?.textContent.trim() || '',"
                    " day: document.querySelector('#cinema-day-head')?.textContent.trim() || ''})")
                check(after["h1"] == cinema_name and after["day"] != before,
                      f"a rail day switches the venue's sessions ({before!r} -> {after['day']!r})")

            # A chain query that no film matches still offers the full cinema
            # list instead of stopping at the two quick venue rows.
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            page.fill("#q", "hoyts")
            page.wait_for_selector("#suggest:not([hidden]) .sug[data-cinema]")
            chain = page.evaluate(
                "() => ({cinemas: document.querySelectorAll('#suggest .sug-cinema').length,"
                " all: document.querySelector('#suggest .sug-all')?.textContent.trim() || '',"
                " data: document.querySelector('#suggest .sug-all')?.getAttribute('data-search-all') || ''})")
            check(chain["cinemas"] == 2 and chain["all"].startswith("See all 12 cinemas") and
                  chain["data"] == "hoyts",
                  f"cinema-only chain query offers See all cinemas ({chain})")
            page.click("#suggest .sug-all")
            page.wait_for_function("location.hash === '#/search/hoyts'")
            page.wait_for_selector(".search-cinemas .cine-link")
            listed = page.evaluate(
                "() => ({rows: document.querySelectorAll('.search-cinemas .cine-link').length,"
                " gaps: [...document.querySelectorAll('.search-cinemas .cine-link')].map(link => {"
                "   const brand = link.querySelector('.vn-brand')?.getBoundingClientRect();"
                "   const branch = link.querySelector('.vn-branch')?.getBoundingClientRect();"
                "   return brand && branch ? branch.left - brand.right : -1; })})")
            check(listed["rows"] == 12 and all(g >= 1 for g in listed["gaps"]),
                  f"See all lists every matching cinema with spaced chain names ({listed['rows']} rows, gaps {listed['gaps'][:3]})")

            # Every displayed cinema name links to that venue's own page.
            def venue_links(selector: str) -> dict:
                return page.evaluate(
                    """(selector) => ({
                      total: document.querySelectorAll(selector).length,
                      bad: [...document.querySelectorAll(selector)]
                        .filter(a => !(a.getAttribute('href') || '').startsWith('#/cinema/'))
                        .map(a => a.outerHTML.slice(0, 120)),
                      badLabel: [...document.querySelectorAll(selector)]
                        .filter(a => !(a.getAttribute('aria-label') || '')
                          .startsWith('Open the cinema page for ')).length
                    })""", selector)

            page.goto(base + "#/search/" + quote(cinema_name), wait_until="networkidle")
            page.wait_for_selector(".search-cinemas .cine-link")
            page.click(".search-cinemas .cine-link")
            page.wait_for_function("location.hash.startsWith('#/cinema/')")
            page.wait_for_selector(".cinema-hero h1")
            check(page.evaluate("() => document.querySelector('.cinema-hero h1').textContent.trim()") == cinema_name,
                  "clicking a search-result cinema opens its cinema page")

            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film-card")
            cards = venue_links(".film-card .film-meta .venue-name-link")
            check(cards["total"] > 0 and not cards["bad"],
                  f"day film cards link cinema names to cinema pages ({cards['total']})")
            first = page.locator(".film-card .film-meta .venue-name-link").first
            label = first.inner_text().strip()
            href = first.get_attribute("href")
            first.click()
            page.wait_for_function("location.hash.startsWith('#/cinema/')")
            page.wait_for_selector(".cinema-hero h1")
            opened_cinema = page.evaluate(
                "() => ({hash: location.hash,"
                " h1: document.querySelector('.cinema-hero h1')?.textContent.trim() || ''})")
            check(opened_cinema["hash"] == href and opened_cinema["h1"] == label,
                  f"clicking a day card cinema name opens that cinema ({label!r})")

            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film-card")
            page.evaluate("() => { document.querySelector('.film-card .film-details').open = true; }")
            page.wait_for_selector(".film-card .venue .venue-name-link", state="attached")
            expanded = venue_links(".film-card .venue .venue-name-link")
            check(expanded["total"] > 0 and not expanded["bad"],
                  f"expanded day cards link venue names ({expanded['total']})")

            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film-card")
            page.click('[data-view="cinema"][data-view-kind="day"]')
            page.wait_for_selector(".cinema-card .venue-name-link")
            grouped = venue_links(".cinema-card .venue-name-link")
            check(grouped["total"] > 0 and not grouped["bad"],
                  f"day-by-cinema cards link cinema names ({grouped['total']})")

            page.goto(base + "#/day/" + bundle["dates"][-1] + "?cinema=" +
                      quote(bundle["cinemas"][0][0]), wait_until="networkidle")
            page.wait_for_selector(".day-scope .venue-name-link")
            scoped = venue_links(".day-scope .venue-name-link")
            check(scoped["total"] == 1 and not scoped["bad"],
                  "scoped day banner links its cinema")

            film_name = bundle["films"][bundle["screenings"][0][1]][0]
            page.goto(base + "#/film/" + quote(film_name), wait_until="networkidle")
            open_all_lazy(page)
            page.wait_for_selector(".venue .venue-name-link", state="attached")
            film_links = venue_links(".venue .venue-name-link")
            check(film_links["total"] > 0 and not film_links["bad"],
                  f"film page venue blocks link cinemas ({film_links['total']})")

            page.goto(base + "#/stats?window=all", wait_until="networkidle")
            page.wait_for_selector(".stat-list a.stat-name[href^='#/cinema/']")
            stats = venue_links(".stat-list a.stat-name[href^='#/cinema/']")
            check(stats["total"] > 0 and not stats["bad"],
                  f"stats top venues link cinemas ({stats['total']})")

            page.goto(base + "#/imax", wait_until="networkidle")
            page.wait_for_selector(".imax-card h2 .venue-name-link")
            imax = venue_links(".imax-card h2 .venue-name-link")
            card_count = page.locator(".imax-card").count()
            check(imax["total"] == card_count and not imax["bad"],
                  f"IMAX guide venue headings link cinemas ({imax['total']}/{card_count})")
            all_links = [cards, expanded, grouped, scoped, film_links, stats, imax]
            check(all(not group.get("badLabel") for group in all_links),
                  "cinema name links carry the accessible cinema-page label")

            # A cinema with nothing on today says so, then lists every upcoming
            # showing by date, and its index card carries the same signal.
            today_idx = 1
            today_iso = bundle["dates"][today_idx]
            venue_rows = defaultdict(list)
            for row in bundle["screenings"]:
                venue_rows[row[3]].append(row)
            target = None
            for vi in sorted(venue_rows):
                if any(r[0] == today_idx for r in venue_rows[vi]):
                    continue
                later = [r for r in venue_rows[vi] if r[0] > today_idx]
                if later:
                    target = (vi, later)
                    break
            check(target is not None,
                  "fixture has a cinema with nothing today and later sessions")
            if target:
                vi, later = target
                cinema_name = bundle["cinemas"][vi][0]
                expected = defaultdict(list)
                for row in later:
                    expected[bundle["dates"][row[0]]].append(row)
                fixed = datetime.combine(date.fromisoformat(today_iso), time(19, 0),
                                         tzinfo=ZoneInfo("Australia/Melbourne"))
                empty_page = browser.new_page(viewport={"width": 390, "height": 844})
                empty_page.clock.install(time=fixed)
                empty_page.goto(base + "#/cinema/" + quote(cinema_name),
                                wait_until="networkidle")
                empty_page.wait_for_selector(".cinema-hero h1")
                state = empty_page.evaluate(
                    """() => ({
                      h1: document.querySelector('.cinema-hero h1')?.textContent.trim() || '',
                      empty: document.querySelector('.cinema-empty-today h2')?.textContent.trim() || '',
                      emptyText: document.querySelector('.cinema-empty-today p')?.textContent.trim() || '',
                      head: document.querySelector('#cinema-upcoming-head')?.textContent.trim() || '',
                      badge: document.querySelector('.cinema-upcoming .day-head .badge')?.textContent.trim() || '',
                      days: [...document.querySelectorAll('.cinema-upcoming-day')].map(s => ({
                        date: s.dataset.date || '',
                        films: [...s.querySelectorAll('.cinema-film-title')].map(e => e.textContent.trim()).sort(),
                        sessions: s.querySelectorAll('.st-when .session').length
                      })),
                      overflow: document.documentElement.scrollWidth > innerWidth
                    })""")
                expected_dates = sorted(expected)
                check(state["h1"] == cinema_name, f"empty-today page is {cinema_name!r}")
                check(state["empty"] == "Nothing showing today",
                      "cinema with nothing today says Nothing showing today")
                check(cinema_name in state["emptyText"] and
                      "Upcoming showings are listed below." in state["emptyText"],
                      "empty-today copy points to the upcoming showings")
                check(state["head"] == "Upcoming showings" and
                      state["badge"] == f"{len(later)} session" + ("" if len(later) == 1 else "s"),
                      f"upcoming heading counts every later session ({state['badge']})")
                check([d["date"] for d in state["days"]] == expected_dates,
                      "upcoming days follow the bundle dates in order")
                check([d["sessions"] for d in state["days"]] ==
                      [len(expected[d]) for d in expected_dates],
                      "every upcoming session is listed under its date")
                check(all(d["films"] == sorted({bundle["films"][r[1]][1] for r in expected[d["date"]]})
                          for d in state["days"]),
                      "upcoming days group sessions under their films")
                check(all(d["date"] > today_iso for d in state["days"]),
                      "empty-today view lists only later dates")
                check(not state["overflow"], "empty-today view does not overflow 390px")
                empty_page.goto(base + "#/cinemas", wait_until="networkidle")
                empty_page.wait_for_selector(".cine")
                index_next = empty_page.evaluate(
                    """(name) => {
                      const href = '#/cinema/' + encodeURIComponent(name);
                      const link = [...document.querySelectorAll('.cine-link')]
                        .find(a => a.getAttribute('href') === href);
                      return link ? (link.closest('.cine').querySelector('.cine-next')?.textContent.trim() || '') : '';
                    }""", cinema_name)
                check(index_next.startswith("Nothing showing today \u00b7 Next "),
                      f"cinema index marks a venue with nothing today ({index_next!r})")
                empty_page.close()

            browser.close()
    finally:
        server.shutdown()

    return report()


if __name__ == "__main__":
    sys.exit(main())
