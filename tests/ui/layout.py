"""Layout and DOM checks for the built SPA. Measurements only, no screenshots.

Run: uv run python tests/ui/layout.py
"""

from __future__ import annotations

import re
import sys
from datetime import date, datetime, time
from urllib.parse import quote
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from harness import check, load_bundle, report, serve


def clock_minute(text: str) -> int:
    """Parse the card's "7:20pm" into minutes past midnight."""
    match = re.match(r"(\d{1,2})(?::(\d{2}))?(am|pm)$", text.strip(), re.I)
    if not match:
        return -1
    hour = int(match.group(1)) % 12
    if match.group(3).lower() == "pm":
        hour += 12
    return hour * 60 + int(match.group(2) or 0)


CONTROLS_JS = r"""
() => {
  const nodes = [...document.querySelectorAll(
    'button, select, input, summary, .rail-day, .tile')]
    .filter(el => el.getClientRects().length);
  return nodes.map(el => {
    const r = el.getBoundingClientRect();
    return {
      tag: el.tagName, cls: el.className || '',
      label: el.getAttribute('aria-label') || '',
      w: Math.round(r.width), h: Math.round(r.height)
    };
  });
}
"""

FOCUS_JS = r"""
() => {
  const el = document.activeElement;
  if (!el) return null;
  const s = getComputedStyle(el);
  return {tag: el.tagName, cls: el.className || '',
          color: s.outlineColor, style: s.outlineStyle, width: s.outlineWidth};
}
"""


def main() -> int:
    bundle = load_bundle()
    film = next((row for row in bundle["films"] if row[6] and row[10] is not None),
                bundle["films"][0])
    server, base = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            for width, height, label in ((320, 800, "320px"), (390, 844, "phone"),
                                         (1280, 800, "desktop")):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(base, wait_until="networkidle")
                page.wait_for_selector(".film, .tile")

                scroll = page.evaluate(
                    "() => ({doc: document.documentElement.scrollWidth, "
                    "client: document.documentElement.clientWidth})")
                check(scroll["doc"] <= scroll["client"] + 1,
                      f"{label}: no horizontal page scroll ({scroll['doc']} <= {scroll['client']})")

                if width == 390:
                    line = page.evaluate(
                        "() => [...document.querySelector('.view-row').children]"
                        ".map(el => Math.round(el.getBoundingClientRect().top))")
                    check(max(line) - min(line) <= 1,
                          f"{label}: view-row controls share one line ({line})")

                if width <= 640:
                    # The selects and the address field sit behind their
                    # disclosure buttons on mobile; open both to measure them.
                    page.click("#filter-toggle")
                    page.click("#near-toggle")
                    heights = page.evaluate(
                        "() => ['.chip', '.select', '.seg-btn', '.layout-btn', "
                        "'#near-q', '.near-me', '#near-toggle', '#filter-toggle', "
                        "'#sort'].map(sel => "
                        "Math.max(...[...document.querySelectorAll(sel)]"
                        ".map(el => el.getBoundingClientRect().height)))")
                    check(min(heights) >= 44,
                          f"{label}: primary controls >= 44px ({[round(h) for h in heights]})")
                    page.click("#near-toggle")
                    page.click("#filter-toggle")

                day_snapshot = page.locator("main").aria_snapshot()
                day_title = page.evaluate(
                    "() => { const t = document.querySelector('.films .film-title')"
                    " || document.querySelector('.poster-grid .tile-title');"
                    " return t ? t.textContent.trim() : ''; }")
                check("heading" in day_snapshot and bool(day_title)
                      and day_title in day_snapshot,
                      f"{label}: day aria snapshot has the heading and a film "
                      f"({day_title!r})")
                rail = page.evaluate(
                    "() => ({current: document.querySelectorAll('#rail [aria-current=\"date\"]').length,"
                    " days: document.querySelectorAll('#rail a').length})")
                check(rail["current"] == 1,
                      f"{label}: exactly one current day in the rail")
                check(rail["days"] == 14,
                      f"{label}: rail shows the 14-day window ({rail['days']})")
                live_count = page.evaluate(
                    "() => !!document.querySelector('.day-head .count[aria-live=\"polite\"]')")
                check(live_count, f"{label}: result count is a live region")

                page.click("[data-layout-toggle]")
                page.wait_for_selector(".poster-grid .tile")
                tile = page.evaluate(
                    "() => { const t = document.querySelector('.poster-grid .tile');"
                    " const title = t.querySelector('.tile-title');"
                    " return {tag: t.tagName, links: t.querySelectorAll('a').length,"
                    " href: t.getAttribute('href') || '',"
                    " title: title ? title.textContent.trim() : '',"
                    " text: t.textContent.trim()}; }")
                check(tile["tag"] == "A" and tile["links"] <= 1,
                      f"{label}: poster tile is one link ({tile['tag']}, {tile['links']} inner)")
                check(tile["href"].startswith("#/film/"),
                      f"{label}: grid tile links to a film ({tile['href'][:24]}…)")
                check(bool(tile["title"]) and tile["title"] in tile["text"],
                      f"{label}: tile link names its title ({tile['title']!r})")

                before = page.evaluate("() => location.hash")
                page.focus("#q")
                page.press("#q", "Enter")
                page.wait_for_timeout(150)
                check(page.evaluate("() => location.hash") == before,
                      f"{label}: empty search query does not navigate")

                page.fill("#q", "dune")
                page.wait_for_selector("#suggest .sug")
                last_sug = page.evaluate(
                    "() => [...document.querySelectorAll('#suggest .sug-title')]"
                    ".pop()?.textContent.trim() || ''")
                check(last_sug.startswith("See all") and "result" in last_sug,
                      f"{label}: suggestions end with {last_sug!r}")
                page.press("#q", "Enter")
                page.wait_for_function("location.hash === '#/search/dune'")
                page.wait_for_function("document.title.startsWith('Search:')")
                search = page.evaluate(
                    "() => ({tiles: document.querySelectorAll('.tile').length, "
                    "filters: getComputedStyle(document.getElementById('filters')).display, "
                    "near: getComputedStyle(document.getElementById('nearbar')).display, "
                    "active: document.activeElement.tagName, "
                    "heading: document.querySelector('h1')?.textContent})")
                check(search["tiles"] > 0, f"{label}: search has result tiles")
                check(search["filters"] == "none" and search["near"] == "none",
                      f"{label}: search hides filters + near bar")
                check(search["active"] == "H1",
                      f"{label}: route change focuses the heading ({search['active']})")
                if search["heading"]:
                    check("Results for" in search["heading"],
                          f"{label}: search heading names the query")

                page.evaluate(
                    f"location.hash = '#/film/{film[0]}'")
                page.wait_for_function("document.title.includes('— cinemelb')")
                film_title = page.locator("h1").inner_text()
                check(film_title == film[1],
                      f"{label}: film page heading is {film[1]!r}")
                page.close()

            # AC-025 / AC-026: control sizes and the token focus ring, at both
            # ends of the layout range. A control is a button, select, input or
            # summary; inline links in a sentence are exempt from 2.5.8.
            rings = {"dark": "rgb(243, 200, 118)", "light": "rgb(125, 86, 13)"}
            for width, height, label in ((320, 800, "320px"), (1280, 800, "desktop")):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(base, wait_until="networkidle")
                page.wait_for_selector(".film, .tile")
                controls = page.evaluate(CONTROLS_JS)
                small = [c for c in controls if c["w"] < 24 or c["h"] < 24]
                check(not small,
                      f"{label}: every control is at least 24x24 "
                      f"({len(controls)} measured, {len(small)} small)")
                named = page.evaluate(
                    "() => [...document.querySelectorAll('input, select')]"
                    ".filter(el => el.getClientRects().length)"
                    ".filter(el => !(el.getAttribute('aria-label') || "
                    "  [...(el.labels || [])].map(l => l.textContent.trim()).join(' ')))"
                    ".map(el => el.id || el.tagName)")
                check(not named, f"{label}: every input/select has an accessible name ({named})")

                page.keyboard.press("Tab")
                focus = page.evaluate(FOCUS_JS)
                theme = page.evaluate("() => document.documentElement.dataset.theme")
                check(bool(focus) and focus["style"] == "solid" and focus["width"] == "2px",
                      f"{label}: keyboard focus shows a 2px ring ({focus and focus['tag']})")
                check(bool(focus) and focus["color"] == rings.get(theme),
                      f"{label}: {theme} ring uses --focus-ring ({focus and focus['color']})")

                page.click("#theme")
                page.keyboard.press("Tab")
                focus = page.evaluate(FOCUS_JS)
                theme = page.evaluate("() => document.documentElement.dataset.theme")
                check(bool(focus) and focus["color"] == rings.get(theme),
                      f"{label}: {theme} ring uses its own token ({focus and focus['color']})")
                page.close()

            # AC-017: grouping and sort persist across a reload, and "Nearest"
            # is absent while no place is set.
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            page.click('[data-view="cinema"]')
            page.select_option("#sort", "title")
            page.reload(wait_until="networkidle")
            page.wait_for_selector(".film")
            persisted = page.evaluate(
                "() => ({group: document.querySelector('[data-view=\"cinema\"]')"
                ".getAttribute('aria-pressed'),"
                " sort: document.getElementById('sort').value,"
                " near: !!document.querySelector('#sort option[value=\"near\"]'),"
                " travel: [...document.querySelectorAll('#sort option')]"
                "   .map(o => o.value).filter(v => v === 'car' || v === 'pt'),"
                " view: localStorage.getItem('cinemelb-view'),"
                " savedSort: localStorage.getItem('cinemelb-sort')})")
            check(persisted["group"] == "true",
                  "grouping survives a reload (aria-pressed on Cinemas)")
            check(persisted["sort"] == "title",
                  f"sort survives a reload ({persisted['sort']})")
            check(not persisted["near"],
                  "Nearest is absent while no place is set")
            check(not persisted["travel"],
                  f"travel sorts are absent while no place is set ({persisted['travel']})")
            check(persisted["savedSort"] == "title" and '"cinema"' in persisted["view"],
                  "preferences are stored under cinemelb-view/cinemelb-sort")
            page.close()

            # AC-023: changing a filter rewrites a polite live region.
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(base + "#/day/" + bundle["dates"][-1], wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            before = page.inner_text(".day-head .count")
            polite = page.get_attribute(".day-head .count", "aria-live")
            page.select_option("#after", "1260")
            page.wait_for_function(
                "(before) => document.querySelector('.day-head .count')"
                ".textContent !== before", arg=before)
            after = page.inner_text(".day-head .count")
            check(polite == "polite" and after != before,
                  f"filter change rewrites the polite count ({before!r} -> {after!r})")
            page.close()

            # AC-027: reduced motion is honoured and the spinner is slowed.
            page = browser.new_page(viewport={"width": 1280, "height": 800},
                                    reduced_motion="reduce")
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".film, .tile")
            motion = page.evaluate(
                "() => { const probe = document.createElement('div');"
                " probe.className = 'spinner'; document.body.appendChild(probe);"
                " const s = getComputedStyle(probe);"
                " const others = [...document.querySelectorAll('*')].filter(el =>"
                "  getComputedStyle(el).animationIterationCount === 'infinite');"
                " return {media: matchMedia('(prefers-reduced-motion: reduce)').matches,"
                "  duration: s.animationDuration, probes: others.length}; }")
            check(motion["media"], "the browser reports reduced motion")
            check(motion["duration"] == "2.4s",
                  f"spinner slows under reduced motion ({motion['duration']})")
            check(motion["probes"] <= 1,
                  f"no other infinite animation runs ({motion['probes']} found)")
            page.close()

            # AC-045 / AC-046: today opens with catchable films, and the card's
            # time pills stay visible at 390px. Pin a 7pm clock on tomorrow's
            # bundle date so the window has a deterministic set of sessions.
            fixed = datetime.combine(date.fromisoformat(bundle["dates"][1]),
                                     time(19, 0),
                                     tzinfo=ZoneInfo("Australia/Melbourne"))
            soon_page = browser.new_page(viewport={"width": 390, "height": 844})
            soon_page.clock.install(time=fixed)
            soon_page.goto(base + "#/day/" + bundle["dates"][1],
                           wait_until="networkidle")
            soon_page.wait_for_selector(".films .film")
            # AC-045 (D-054): on a phone the module starts collapsed as a
            # one-line summary, so the first film sits near the top of the fold.
            collapsed = soon_page.evaluate(
                "() => { const d = document.querySelector('details.soon');"
                " const s = d ? d.querySelector('summary.soon-head') : null;"
                " const r = s ? s.getBoundingClientRect() : null;"
                " const film = document.querySelector('.films .film');"
                " return {details: !!d, open: !!(d && d.open),"
                "  head: s ? s.querySelector('h2')?.textContent.trim() || '' : '',"
                "  count: s ? s.querySelector('.soon-count')?.textContent.trim() || '' : '',"
                "  caret: !!(s && s.querySelector('.soon-caret')),"
                "  visibleFold: [...(d ? d.querySelectorAll('.soon-row') : [])]"
                "    .some(row => row.checkVisibility ? row.checkVisibility() : row.getClientRects().length > 0),"
                "  h: r ? Math.round(r.height) : 0,"
                "  filmTop: film ? Math.round(film.getBoundingClientRect().top) : null,"
                "  vh: innerHeight}; }")
            check(collapsed["details"] and not collapsed["open"],
                  f"390px Starting soon starts collapsed ({collapsed})")
            check(collapsed["head"] == "Starting soon"
                  and "film" in collapsed["count"] and collapsed["caret"],
                  f"the collapsed summary still names the module and count ({collapsed})")
            check(not collapsed["visibleFold"],
                  f"collapsed Starting soon hides its rows until asked ({collapsed})")
            check(collapsed["h"] >= 44 and collapsed["filmTop"] is not None
                  and collapsed["filmTop"] < collapsed["vh"] - 100,
                  f"collapsed module is one tap row and the first film is in view "
                  f"({collapsed['h']}px, film top {collapsed['filmTop']}/{collapsed['vh']})")
            soon_page.click("summary.soon-head")
            soon_page.wait_for_function(
                "() => document.querySelector('details.soon')?.open === true")
            soon = soon_page.evaluate(
                "() => ({head: document.querySelector('.soon-head h2')"
                "   ?.textContent.trim() || '',"
                "  label: document.querySelector('.soon-count')"
                "   ?.textContent.trim() || '',"
                "  rows: [...document.querySelectorAll('.soon-row')].map(r => ({"
                "    time: r.querySelector('.soon-time .time')"
                "      ?.textContent.trim() || '',"
                "    title: r.querySelector('.soon-title')"
                "      ?.textContent.trim() || '',"
                "    meta: r.querySelector('.soon-meta')"
                "      ?.textContent.trim() || '',"
                "    venueHref: r.querySelector('.soon-meta a.venue-name-link')"
                "      ?.getAttribute('href') || '',"
                "    href: r.querySelector('a.soon-time')"
                "      ?.getAttribute('href') || '',"
                "    target: r.querySelector('a.soon-time')"
                "      ?.getAttribute('target') || '',"
                "    rel: r.querySelector('a.soon-time')"
                "      ?.getAttribute('rel') || '',"
                "    label: r.querySelector('a.soon-time')"
                "      ?.getAttribute('aria-label') || ''"
                "  }))})")
            check(soon["head"] == "Starting soon",
                  f"today opens with a Starting soon heading ({soon['head']!r})")
            check(1 <= len(soon["rows"]) <= 5,
                  f"the module lists at most five films ({len(soon['rows'])})")
            check("next 2 hours" in soon["label"],
                  f"the module names its two-hour window ({soon['label']!r})")
            check(all(r["time"] and r["title"] and r["meta"] for r in soon["rows"]),
                  "every starting-soon row names time, film and venue")
            check(all(r["venueHref"].startswith("#/cinema/") for r in soon["rows"]),
                  f"every starting-soon venue name links its cinema ({len(soon['rows'])})")
            shows = [clock_minute(r["time"]) for r in soon["rows"]]
            check(all(19 * 60 + 20 <= m <= 21 * 60 for m in shows),
                  f"every row starts within the catchable two hours ({shows})")
            check(shows == sorted(shows),
                  f"rows are ordered by start time without a place ({shows})")
            tickets = [r for r in soon["rows"] if r["href"]]
            check(bool(tickets) and all(
                t["href"].startswith("https://") and t["target"] == "_blank"
                and "noopener" in t["rel"] and t["label"].startswith("Tickets for ")
                for t in tickets),
                  f"starting-soon ticket links are safe and named ({len(tickets)})")
            card_times = soon_page.evaluate(
                "() => { const c = document.querySelector('.films .film');"
                " const t = c ? c.querySelector('.film-times') : null;"
                " return {display: t ? getComputedStyle(t).display : '',"
                "  times: t ? t.querySelectorAll('.time').length : 0}; }")
            check(card_times["display"] != "none" and card_times["times"] > 0,
                  f"390px card shows its times ({card_times})")

            # AC-045 (D-054): the choice is remembered, and desktop starts open.
            soon_page.click("summary.soon-head")
            soon_page.wait_for_function(
                "() => document.querySelector('details.soon')?.open === false")
            stored = soon_page.evaluate(
                "() => localStorage.getItem('cinemelb-soon')")
            soon_page.reload(wait_until="networkidle")
            soon_page.wait_for_selector(".films .film")
            after = soon_page.evaluate(
                "() => ({open: document.querySelector('details.soon')?.open,"
                " stored: localStorage.getItem('cinemelb-soon')})")
            check(stored == "closed" and after["open"] is False,
                  f"a collapsed Starting soon stays collapsed on reload ({stored}, {after})")
            soon_page.click("summary.soon-head")
            soon_page.wait_for_function(
                "() => document.querySelector('details.soon')?.open === true")
            soon_page.reload(wait_until="networkidle")
            soon_page.wait_for_selector(".films .film")
            reopened = soon_page.evaluate(
                "() => ({open: document.querySelector('details.soon')?.open,"
                " stored: localStorage.getItem('cinemelb-soon')})")
            check(reopened["open"] is True and reopened["stored"] == "open",
                  f"an opened Starting soon stays open on reload ({reopened})")
            desk_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            desk_page = desk_ctx.new_page()
            desk_page.clock.install(time=fixed)
            desk_page.goto(base + "#/day/" + bundle["dates"][1], wait_until="networkidle")
            desk_page.wait_for_selector(".films .film")
            desk = desk_page.evaluate(
                "() => { const d = document.querySelector('details.soon');"
                " return {open: !!d && d.open,"
                "  rows: d ? d.querySelectorAll('.soon-row').length : 0,"
                "  visible: d ? d.querySelector('.soon-list').getClientRects().length > 0 : false}; }")
            check(desk["open"] and desk["rows"] > 0 and desk["visible"],
                  f"desktop Starting soon starts open with its rows ({desk})")
            desk_ctx.close()

            # AC-051: trending/new pills come from the bundle, are real text, and
            # appear on the day card, the poster tile and the film page.
            pop_page = browser.new_page(viewport={"width": 390, "height": 844})
            pop_page.clock.install(time=fixed)
            pop_page.goto(base, wait_until="networkidle")
            pop_page.wait_for_selector(".films .film")
            pop = pop_page.evaluate(
                "() => { const S = window.CINEMELB.state;"
                " const rankKeys = Object.keys(S.trending);"
                " const first = document.querySelector('.films .film');"
                " const pills = [...document.querySelectorAll('.pbadge')]"
                "   .map(p => p.textContent.trim());"
                " const inHead = !!document.querySelector('.film-head .pbadge, "
                "   .film-head .pbadges');"
                " const titleClipped = first"
                "   ? first.querySelector('.film-title').scrollWidth >"
                "     first.querySelector('.film-title').clientWidth + 1 : false;"
                " return {trending: rankKeys.length, fresh: (S.fresh || []).length,"
                "   pills: pills.length, trendingPills: pills.filter(t => /^Trending #/.test(t)).length,"
                "   newPills: pills.filter(t => t === 'New').length,"
                "   inHead: inHead, titleClipped: titleClipped,"
                "   ranks: rankKeys.map(k => S.trending[k])"
                "     .sort((a, b) => a - b),"
                "   scroll: document.documentElement.scrollWidth"
                "     <= document.documentElement.clientWidth + 1}; }")
            check(1 <= pop["trending"] <= 15 and pop["fresh"] > 0,
                  f"390px the build ships trending (up to 15) and new keys "
                  f"({pop['trending']}, {pop['fresh']})")
            check(pop["ranks"] == list(range(1, pop["trending"] + 1)),
                  f"390px ranks are a gapless 1..N with N<=15 ({pop['ranks']})")
            check(pop["trendingPills"] >= 1 and pop["newPills"] >= 1,
                  f"390px both pill kinds render as text "
                  f"({pop['trendingPills']} trending, {pop['newPills']} new)")
            check(pop["inHead"], "390px the pills sit beside the title")
            check(pop["scroll"], "390px the pills add no horizontal scroll")
            # Grid view: the same badge renderer on a poster tile.
            pop_page.click("[data-layout-toggle]")
            pop_page.wait_for_selector(".poster-grid .tile")
            grid = pop_page.evaluate(
                "() => ({tiles: document.querySelectorAll('.poster-grid .tile').length,"
                " pilled: document.querySelectorAll('.poster-grid .pbadge').length})")
            check(grid["pilled"] >= 1 and grid["tiles"] > grid["pilled"],
                  f"390px grid tiles carry pills ({grid['pilled']} of {grid['tiles']})")
            # Film page: the hero carries the pill for a ranked film.
            pop_page.goto(base + "#/film/" +
                          pop_page.evaluate("() => Object.keys"
                          "(window.CINEMELB.state.trending)[0]"),
                          wait_until="networkidle")
            pop_page.wait_for_selector(".film-hero")
            hero = pop_page.evaluate(
                "() => [...document.querySelectorAll('.film-hero .pbadge')]"
                "   .map(p => p.textContent.trim())")
            check(any(t.startswith("Trending #") for t in hero),
                  f"390px the film hero carries its rank ({hero})")
            pop_page.close()

            soon_page.close()

            # AC-049/AC-050: the venue index groups every venue by chain, keeps
            # the independents last, and marks each chain with a drawn badge.
            for width, height, label in ((390, 844, "390px"), (1280, 800, "desktop")):
                cine_page = browser.new_page(viewport={"width": width, "height": height})
                cine_page.clock.install(time=fixed)
                cine_page.goto(base + "#/cinemas", wait_until="networkidle")
                cine_page.wait_for_selector(".cine")
                cine = cine_page.evaluate(
                    "() => ({title: document.title,"
                    " groups: [...document.querySelectorAll('.cine-group')].map("
                    "   s => s.querySelector('.cine-group-head').textContent.trim()),"
                    " venues: document.querySelectorAll('.cine').length,"
                    " heads: [...document.querySelectorAll('.cine-name')]"
                    "   .map(h => h.textContent.trim()).length,"
                    " addresses: document.querySelectorAll('.cine-addr').length,"
                    " next: [...document.querySelectorAll('.cine-next')]"
                    "   .map(p => p.textContent.trim()),"
                    " labels: [...document.querySelectorAll('.cine')].map(li => {"
                    "   const n = li.querySelector('.cine-name');"
                    "   const c = window.CINEMELB.state.cinemas"
                    "     .find(v => v[0] === n.textContent.trim()) || ['', ''];"
                    "   const chain = c[1] || '', sub = c[2] || '';"
                    "   const rest = chain && c[0].indexOf(chain + ' ') === 0"
                    "     ? c[0].slice(chain.length + 1) : '';"
                    "   const branch = n.querySelector('.vn-branch');"
                    "   const subEl = li.querySelector('.cine-sub');"
                    "   return {found: !!c[0], branch: branch ? branch.textContent.trim() : '',"
                    "     rest: rest, shownSub: subEl ? subEl.textContent.trim() : '',"
                    "     wantSub: sub && (' ' + c[0].toLowerCase() + ' ')"
                    "       .indexOf(' ' + sub.toLowerCase() + ' ') < 0 ? sub : ''}; }),"
                    " splitStyle: (() => {"
                    "   const br = document.querySelector('.cine-name .vn-branch');"
                    "   const b = br && br.previousElementSibling;"
                    "   if (!b) return null;"
                    "   const bs = getComputedStyle(b), rs = getComputedStyle(br);"
                    "   return {brand: bs.fontWeight, branch: rs.fontWeight,"
                    "     sameColor: bs.color === rs.color}; })(),"
                    " badges: [...document.querySelectorAll('.chain-badge')].map("
                    "   b => ({chain: b.dataset.chain, hidden: b.getAttribute('aria-hidden'),"
                    "     color: getComputedStyle(b).color,"
                    "     box: Math.round(b.getBoundingClientRect().width),"
                    "     tall: Math.round(b.getBoundingClientRect().height),"
                    "     mask: b.classList.contains('is-mask')})),"
                    " filters: document.getElementById('filters').hidden,"
                    " near: document.getElementById('nearbar').hidden,"
                    " scroll: document.documentElement.scrollWidth"
                    "   <= document.documentElement.clientWidth + 1})")
                check(cine["title"].startswith("Cinemas"),
                      f"{label} #/cinemas sets its own title ({cine['title']!r})")
                check(cine["venues"] == cine["heads"] > 0,
                      f"{label} one card and one h3 per venue ({cine['venues']})")
                check(len(cine["groups"]) >= 5 and "Independent" in cine["groups"][-1],
                      f"{label} chains group the index, independents last "
                      f"({cine['groups']})")
                check(cine["filters"] and cine["near"],
                      f"{label} the day controls are hidden on the index")
                check(cine["scroll"], f"{label} the index has no horizontal scroll")
                check(all("sessions ahead" in n or "No sessions" in n
                          for n in cine["next"]),
                      f"{label} every venue names the sessions ahead ({len(cine['next'])})")
                check(len(cine["badges"]) == 5,
                      f"{label} every chain with a wordmark is marked "
                      f"({len(cine['badges'])} badges)")
                check(all(b["hidden"] == "true" and b["box"] >= 20
                          for b in cine["badges"]),
                      f"{label} badges are decorative and drawn ({cine['badges'][:2]})")
                check({b["chain"] for b in cine["badges"]} ==
                      {"Village", "Hoyts", "Reading", "Palace", "Acmi"},
                      f"{label} the wordmark chains are inked "
                      f"({sorted({b['chain'] for b in cine['badges']})})")
                # A mask whose source PNG is mostly padding renders the letters
                # at half size and still passes every width check, so assert the
                # drawn box too: all marks sit on one 15px baseline, and Palace's
                # cropped 459x62 ink must not be squashed back to its 460x84 canvas.
                check(all(b["tall"] == cine["badges"][0]["tall"] == 15
                          for b in cine["badges"]),
                      f"{label} every mark draws on one 15px baseline "
                      f"({[b['tall'] for b in cine['badges']]})")
                palace = next(b for b in cine["badges"] if b["chain"] == "Palace")
                check(palace["mask"] and round(palace["box"] / 15, 1) == 7.4,
                      f"{label} Palace's mask is cropped to its ink "
                      f"({palace['box']}x15, aspect {round(palace['box'] / 15, 2)})")
                check(all(v["found"] for v in cine["labels"]),
                      f"{label} every venue name is the stored name")
                check(all(v["branch"] == v["rest"] for v in cine["labels"]),
                      f"{label} a chain's branch is only styled, never renamed "
                      f"({[v['rest'] for v in cine['labels'] if v['branch'] != v['rest']][:3]})")
                check(all(v["shownSub"] == v["wantSub"] for v in cine["labels"]),
                      f"{label} the suburb appears once, only when the name "
                      f"does not already say it "
                      f"({[(v['shownSub'], v['wantSub']) for v in cine['labels'] if v['shownSub'] != v['wantSub']][:3]})")
                check(cine["splitStyle"] and
                      cine["splitStyle"]["brand"] != cine["splitStyle"]["branch"] and
                      not cine["splitStyle"]["sameColor"],
                      f"{label} the branch reads lighter than its brand "
                      f"({cine['splitStyle']})")
                cine_page.close()

            # AC-047: a granted permission is used silently; a first-time
            # visitor (permission still "prompt") is not asked on load.
            geo_ctx = browser.new_context(
                viewport={"width": 1280, "height": 800},
                geolocation={"latitude": -37.8136, "longitude": 144.9631},
                permissions=["geolocation"])
            geo_page = geo_ctx.new_page()
            geo_page.clock.install(time=fixed)
            geo_page.goto(base, wait_until="networkidle")
            geo_page.wait_for_selector(".films .film")
            geo_page.wait_for_function(
                "() => window.CINEMELB.state.place"
                " && window.CINEMELB.state.place.source === 'geolocation'")
            geo = geo_page.evaluate(
                "() => ({source: window.CINEMELB.state.place.source,"
                " name: window.CINEMELB.state.place.name,"
                " stored: localStorage.getItem('cinemelb-place'),"
                " dist: /(km|m) ~\\d+ min drive ~\\d+ min PT/.test("
                "   document.querySelector('.film-meta')?.textContent || ''),"
                " soonDist: [...document.querySelectorAll('.soon-meta')]"
                "   .every(e => /(km|m) ~\\d+ min drive ~\\d+ min PT/.test(e.textContent)),"
                " pressed: document.getElementById('near-me')"
                "   ?.getAttribute('aria-pressed')})")
            check(geo["source"] == "geolocation" and geo["name"] == "your location",
                  f"granted permission sets the place silently ({geo['source']!r})")
            check(geo["stored"] is None,
                  "GPS coordinates are not written to localStorage")
            check(geo["dist"], "cards show distance without a tap")
            check(geo["soonDist"], "starting-soon rows show distance without a tap")
            check(geo["pressed"] == "true", "the Near me control reflects the place")
            geo_page.click("[data-near-clear]")
            geo_page.wait_for_function("() => !window.CINEMELB.state.place")
            cleared = geo_page.evaluate(
                "() => ({flag: localStorage.getItem('cinemelb-nolocate'),"
                " stored: localStorage.getItem('cinemelb-place')})")
            check(cleared["flag"] == "1" and cleared["stored"] is None,
                  f"Clear records the opt-out without storing a coordinate ({cleared})")
            geo_page.reload(wait_until="networkidle")
            geo_page.wait_for_selector(".films .film")
            check(geo_page.evaluate("() => !window.CINEMELB.state.place"),
                  "a cleared location is not silently reacquired on reload")
            geo_ctx.close()

            # AC-048: both estimates on every surface, each with its own drawn
            # icon, and the two travel sorts order by leave-by time under each
            # mode and persist.
            travel_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            travel_page = travel_ctx.new_page()
            travel_page.add_init_script(
                "try { localStorage.setItem('cinemelb-place', JSON.stringify("
                "{name: 'Brunswick', lat: -37.766, lon: 144.961,"
                " source: 'gazetteer'})); } catch (e) {}")
            travel_page.clock.install(time=fixed)
            travel_page.goto(base, wait_until="networkidle")
            travel_page.wait_for_selector(".films .film")
            travel = travel_page.evaluate(
                "() => { const metas = [...document.querySelectorAll('.film-meta')];"
                "  const soon = [...document.querySelectorAll('.soon-meta')];"
                "  const pair = el => {"
                "    const car = el.querySelector('.travel-car');"
                "    const pt = el.querySelector('.travel-pt');"
                "    if (!car || !pt) return null;"
                "    return {car: car.textContent.trim(), pt: pt.textContent.trim(),"
                "      carIcon: !!car.querySelector('.travel-icon'),"
                "      ptIcon: !!pt.querySelector('.travel-icon'),"
                "      carFirst: !!(car.compareDocumentPosition(pt)"
                "        & Node.DOCUMENT_POSITION_FOLLOWING),"
                "      links: [car, pt].map(el => el.tagName === 'A' && {"
                "        href: el.getAttribute('href'), tag: el.tagName,"
                "        label: el.getAttribute('aria-label') || '',"
                "        target: el.getAttribute('target'),"
                "        rel: el.getAttribute('rel') || '',"
                "        mode: (el.getAttribute('href').match(/travelmode=([a-z]+)/)"
                "          || [])[1]}).filter(Boolean)}; };"
                "  const all = [...metas, ...soon];"
                "  return {cards: metas.map(pair).filter(Boolean).length,"
                "    cardsAll: metas.length,"
                "    soonAll: soon.length && soon.every(e => pair(e)),"
                "    sample: metas.map(pair).find(Boolean),"
                "    linked: all.map(pair).filter(p => p && p.links.length === 2).length,"
                "    pairsAll: all.map(pair).filter(Boolean).length,"
                "    icons: document.querySelectorAll('.travel-icon').length}; }")
            check(travel["cards"] == travel["cardsAll"] > 0,
                  f"every card shows the car/PT pair ({travel['cards']}/"
                  f"{travel['cardsAll']})")
            check(travel["soonAll"],
                  "every starting-soon row shows the car/PT pair")
            check(travel["sample"] and travel["sample"]["carIcon"]
                  and travel["sample"]["ptIcon"],
                  f"each estimate carries its own drawn icon ({travel['sample']})")
            check(travel["sample"] and travel["sample"]["carFirst"]
                  and " drive" in travel["sample"]["car"]
                  and travel["sample"]["pt"].endswith(" PT"),
                  f"car leads, PT follows, words name the mode ({travel['sample']})")
            check(travel["icons"] >= travel["cards"] * 2,
                  f"one icon per estimate, no stray icons ({travel['icons']})")
            check(travel["linked"] == travel["pairsAll"] > 0,
                  f"each estimate is a Maps link ({travel['linked']}/"
                  f"{travel['pairsAll']})")
            links = (travel["sample"] or {}).get("links") or []
            check(len(links) == 2
                  and links[0]["mode"] == "driving" and links[1]["mode"] == "transit",
                  f"car opens driving and PT opens transit ({links})")
            check(all(l["href"].startswith("https://www.google.com/maps/dir/?api=1")
                      and "destination=-3" in l["href"] and "origin=" not in l["href"]
                      and l["target"] == "_blank" and "noopener" in l["rel"]
                      for l in links),
                  f"links carry a destination, no origin, and open a new tab ({links})")
            check(all("drive" in l["label"] or "transit" in l["label"] for l in links),
                  f"link names say which mode they open ({[l['label'] for l in links]})")

            # The two modes must be able to disagree: PT ranks a
            # better-connected venue over a nearer-by-road one, so switching
            # the sort rewrites the first card.
            travel_page.goto(base + "#/day/" + bundle["dates"][1],
                             wait_until="networkidle")
            travel_page.wait_for_selector(".films .film")
            firsts = {}
            for mode in ("car", "pt"):
                travel_page.select_option("#sort", mode)
                travel_page.wait_for_timeout(150)
                firsts[mode] = travel_page.evaluate(
                    "() => document.querySelector('.films .film .film-title')"
                    ".textContent.trim()")
            check(firsts["car"] and firsts["pt"],
                  f"both travel sorts render a first card ({firsts})")
            check(travel_page.evaluate("() => window.CINEMELB.state.sort") == "pt",
                  "the travel sort is the active mode")
            travel_page.reload(wait_until="networkidle")
            travel_page.wait_for_selector(".films .film")
            stored = travel_page.evaluate(
                "() => ({sort: document.getElementById('sort').value,"
                " saved: localStorage.getItem('cinemelb-sort'),"
                " head: document.querySelector('.films .film .film-title')"
                "   .textContent.trim()})")
            check(stored["sort"] == "pt" and stored["saved"] == "pt",
                  f"a travel sort persists across a reload ({stored['saved']!r})")
            check(stored["head"] == firsts["pt"],
                  f"a reload keeps the PT order ({stored['head']!r})")

            # Clearing the place drops the travel sort back to Soonest and
            # removes both options instead of leaving an unexplainable order.
            travel_page.click("[data-near-clear]")
            travel_page.wait_for_function("() => !window.CINEMELB.state.place")
            after_clear = travel_page.evaluate(
                "() => ({sort: window.CINEMELB.state.sort,"
                " options: [...document.querySelectorAll('#sort option')]"
                "   .map(o => o.value)})")
            check(after_clear["sort"] == "soonest",
                  f"clearing the place falls back to Soonest ({after_clear['sort']})")
            check("car" not in after_clear["options"]
                  and "pt" not in after_clear["options"],
                  f"clearing the place removes the travel sorts ({after_clear['options']})")
            travel_ctx.close()

            # D-042 / AC-059 / AC-060: every route fits at 320/390/1280, the
            # new pages carry their exact title/h1 and hide the day chrome,
            # and focus lands on the h1 after in-app navigation.
            route_cases = [
                ("#/", None, None, "Films", False),
                ("#/day/" + bundle["dates"][1], None, None, "Films", False),
                ("#/film/" + quote(film[0]), None, None, "Films", False),
                ("#/search/dune", None, None, "Films", False),
                ("#/trending", "Trending in Melbourne \u2014 cinemelb",
                 "Trending in Melbourne", "Trending", True),
                ("#/trending?view=new", "Trending in Melbourne \u2014 cinemelb",
                 "Trending in Melbourne", "Trending", True),
                ("#/trending?view=all", "Trending in Melbourne \u2014 cinemelb",
                 "Trending in Melbourne", "Trending", True),
                ("#/stats", "Melbourne cinema stats \u2014 cinemelb",
                 "Melbourne cinema stats", "Stats", True),
                ("#/stats?window=30d", "Melbourne cinema stats \u2014 cinemelb",
                 "Melbourne cinema stats", "Stats", True),
                ("#/stats?window=all", "Melbourne cinema stats \u2014 cinemelb",
                 "Melbourne cinema stats", "Stats", True),
                ("#/offbeat", "Offbeat \u2014 cinemelb", "Offbeat", "Offbeat", True),
                ("#/retro", "Retro \u2014 cinemelb", "Retro", "Retro", True),
                ("#/cinemas", None, None, "Cinemas", False),
                ("#/cinema/" + quote("IMAX Melbourne"), None, "IMAX Melbourne", "Cinemas", False),
                ("#/imax", None, None, "IMAX", False),
            ]
            routes_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            routes_page = routes_ctx.new_page()
            routes_page.clock.install(time=fixed)
            routes_page.goto(base + "#/imax", wait_until="networkidle")
            routes_page.wait_for_selector("#main h1")
            for width, height, label in ((320, 800, "320px"), (390, 844, "phone"),
                                         (1280, 800, "desktop")):
                routes_page.set_viewport_size({"width": width, "height": height})
                for hash_, exp_title, exp_h1, nav_label, hidden_chrome in route_cases:
                    routes_page.evaluate("h => { location.hash = h; }", hash_)
                    routes_page.wait_for_timeout(60)
                    routes_page.wait_for_selector("#main h1")
                    data = routes_page.evaluate(
                        "() => { const main = document.getElementById('main');"
                        " const h1 = main.querySelector('h1');"
                        " const vis = sel => { const el = document.querySelector(sel);"
                        "   return !!(el && el.getClientRects().length); };"
                        " const active = document.activeElement;"
                        " return {doc: document.documentElement.scrollWidth,"
                        "   client: document.documentElement.clientWidth,"
                        "   title: document.title, h1: h1 ? h1.textContent.trim() : '',"
                        "   focus: active ? {tag: active.tagName, isH1: active === h1,"
                        "     text: active.textContent.trim()} : null,"
                        "   nav: document.querySelector('#page-nav [aria-current=\"page\"]')"
                        "     ?.textContent.trim() || '',"
                        "   navCount: document.querySelectorAll('#page-nav a').length,"
                        "   navIcons: document.querySelectorAll('#page-nav a svg.ui-icon').length,"
                        "   rail: vis('#rail'), filters: vis('#filters'),"
                        "   nearbar: vis('#nearbar')}; }")
                    check(data["doc"] <= data["client"] + 1,
                          f"{label} {hash_}: no horizontal scroll ({data['doc']} <= {data['client']})")
                    check(bool(data["title"]) and (exp_title is None or data["title"] == exp_title),
                          f"{label} {hash_}: title is exact ({data['title']!r})")
                    check(bool(data["h1"]) and (exp_h1 is None or data["h1"] == exp_h1),
                          f"{label} {hash_}: h1 is exact ({data['h1']!r})")
                    check(data["nav"] == nav_label and data["navCount"] == 7
                          and data["navIcons"] == 7,
                          f"{label} {hash_}: nav marks {nav_label} ({data['nav']!r}, {data['navCount']} links, "
                          f"{data['navIcons']} icons)")
                    check(data["focus"] and data["focus"]["isH1"]
                          and data["focus"]["text"] == data["h1"],
                          f"{label} {hash_}: focus lands on h1 ({data['focus']})")
                    if hidden_chrome:
                        check(not data["rail"] and not data["filters"] and not data["nearbar"],
                              f"{label} {hash_}: day chrome hidden ({data['rail']}, {data['filters']}, {data['nearbar']})")
                    elif hash_.startswith("#/film/"):
                        check(not data["rail"],
                              f"{label} {hash_}: film page hides the global day rail")
            routes_ctx.close()

            # Static path pages (D-056): real URLs boot the SPA into the same
            # route as their hash equivalents, so crawling and sharing land on
            # the right venue/film rather than the home day view.
            path_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            path_page = path_ctx.new_page()
            path_page.clock.install(time=fixed)
            first_cinema = bundle["cinemas"][0][0]
            cinema_slug = re.sub(r"[^a-z0-9]+", "-",
                                 first_cinema.lower()).strip("-")
            first_film = bundle["films"][0]
            path_cases = [
                ("cinemas/", "Cinemas", "Cinemas",
                 "Cinemas — cinemelb", None),
                ("films/", "Trending in Melbourne", "Trending",
                 "Trending in Melbourne — cinemelb", None),
                ("cinemas/" + cinema_slug + "/", first_cinema, "Cinemas",
                 first_cinema, "#/cinema/"),
                ("films/" + quote(first_film[0]) + "/", first_film[1],
                 "Films", first_film[1], "#/cinema/"),
            ]
            for rel, exp_h1, exp_nav, exp_title_part, link_prefix in path_cases:
                path_page.goto(base + rel, wait_until="networkidle")
                path_page.wait_for_selector("#main h1")
                data = path_page.evaluate(
                    "() => ({title: document.title,"
                    " h1: document.querySelector('#main h1').textContent.trim(),"
                    " nav: document.querySelector('#page-nav [aria-current=\"page\"]')"
                    "   ?.textContent.trim() || '',"
                    " links: [...document.querySelectorAll('#main a')]"
                    "   .map(a => a.getAttribute('href') || '')})")
                check(exp_h1 in data["h1"] and exp_title_part in data["title"],
                      f"path /{rel}: SPA renders the right page ({data['h1']!r}, {data['title']!r})")
                check(data["nav"] == exp_nav,
                      f"path /{rel}: nav marks {exp_nav} ({data['nav']!r})")
                if link_prefix:
                    check(any(h.startswith(link_prefix) for h in data["links"]),
                          f"path /{rel}: in-app links stay hash-routed ({link_prefix})")
            path_ctx.close()

            prompt_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            prompt_page = prompt_ctx.new_page()
            prompt_page.add_init_script(
                "window.__geoAsked = 0;"
                "try { const g = navigator.geolocation;"
                " const orig = g.getCurrentPosition.bind(g);"
                " g.getCurrentPosition = function () { window.__geoAsked++;"
                "  return orig.apply(g, arguments); }; } catch (e) {}")
            prompt_page.clock.install(time=fixed)
            prompt_page.goto(base, wait_until="networkidle")
            prompt_page.wait_for_selector(".films .film")
            asked = prompt_page.evaluate("() => window.__geoAsked")
            check(asked == 0,
                  f"a prompt-state visitor is not asked on load ({asked})")
            prompt_ctx.close()

            browser.close()
    finally:
        server.shutdown()

    return report()


if __name__ == "__main__":
    sys.exit(main())
