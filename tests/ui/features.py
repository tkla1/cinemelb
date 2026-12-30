"""Feature checks: IMAX guide/filter and ticket availability badges.

Run: uv run python tests/ui/features.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import date, datetime, time as dtime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from harness import check, load_bundle, open_all_lazy, report, serve


def format_prefixed_avail(tag: str) -> bool:
    """Availability wording must name the format first (e.g. IMAX · ...)."""
    fmt, sep, rest = tag.partition(" \u00b7 ")
    if not fmt or not sep:
        return False
    return bool(re.match(
        r"^(?:Limited seats left|Only \d+ seats? left|"
        r"Only front-row seats left|Only accessible seats left)(?: \u00b7 |$)",
        rest))


def main() -> int:
    bundle = load_bundle()
    dates = bundle["dates"]
    imax = bundle.get("imax") or []
    check(len(imax) >= 3, f"fixture: IMAX metadata lists {len(imax)} venues")
    widths = [float(v.get("screen_width_m") or 0) for v in imax]
    check(max(widths) > 0 and widths.count(max(widths)) == 1,
          "fixture: one IMAX venue has the largest screen")
    today = date.today().isoformat()
    check(today in dates, f"fixture: today {today} is in the bundle")
    di = dates.index(today)
    formats = bundle.get("formats") or []
    imax_formats = {i for i, f in enumerate(formats) if "imax" in f.lower()}
    imax_days = []
    for d in range(len(dates)):
        rows_d = [r for r in bundle["screenings"] if r[0] == d]
        has_imax = any(r[4] in imax_formats for r in rows_d)
        has_other = any(r[4] not in imax_formats for r in rows_d)
        if has_imax and has_other:
            imax_days.append((d, len({r[1] for r in rows_d})))
    filter_day = max(imax_days)[0] if imax_days else di
    filter_date = dates[filter_day]
    avail = (bundle.get("availability") or {}).get("rows") or []
    limited = [r for r in bundle["screenings"]
               if r[0] == di and r[9] >= 0 and r[9] < len(avail) and avail[r[9]][0] in (1, 2)]
    check(bool(limited), "fixture: today has a limited/front-only session")
    future_avail = [r for r in bundle["screenings"]
                    if r[0] > di and r[9] >= 0 and r[9] < len(avail)
                    and avail[r[9]][0] in (0, 1, 2)]

    # Expected Trending/Stats models from the bundle at a fixed midnight.
    # Mirrors the client's late-night row shift: a session before 3am belongs
    # to the previous listing day, and day 0's late rows are dropped.
    LATE = 180
    kept = []
    for raw in bundle["screenings"]:
        day_i, fi, minute, ci = raw[0], raw[1], raw[2], raw[3]
        if minute < LATE:
            if day_i == 0:
                continue
            day_i -= 1
            minute += 1440
        kept.append((day_i, fi, minute, ci))
    upcoming = [r for r in kept if r[0] * 1440 + r[2] >= di * 1440]
    check(bool(upcoming), "fixture: upcoming sessions exist at fixed midnight")
    upcoming_counts = Counter(r[1] for r in upcoming)
    films = bundle["films"]
    key_by_film = {i: f[0] for i, f in enumerate(films)}
    film_by_key = {f[0]: i for i, f in enumerate(films)}
    title_by_film = {i: f[1] for i, f in enumerate(films)}
    ranks = bundle.get("trending") or {}
    expected_views = {
        "trending": [k for k in sorted(ranks, key=lambda k: (ranks[k], k))
                     if film_by_key.get(k) is not None
                     and upcoming_counts[film_by_key[k]] > 0],
        "new": [],
        "all": [key_by_film[i] for i in sorted(
            upcoming_counts,
            key=lambda i: (-upcoming_counts[i], title_by_film[i].lower(), key_by_film[i]))],
    }
    seen_new = set()
    for k in bundle.get("new") or []:
        if k in seen_new:
            continue
        seen_new.add(k)
        fi_new = film_by_key.get(k)
        if fi_new is not None and upcoming_counts[fi_new] > 0:
            expected_views["new"].append(k)

    def clock_text(minute: int) -> str:
        m = ((minute % 1440) + 1440) % 1440
        h, mm = m // 60, m % 60
        suffix = "pm" if h >= 12 else "am"
        h12 = h % 12 or 12
        return f"{h12}" + (f":{mm:02d}" if mm else "") + suffix

    def short_day(iso: str) -> str:
        d = date.fromisoformat(iso)
        return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"

    def expected_meta(key: str) -> str:
        fi = film_by_key[key]
        rows = sorted([r for r in upcoming if r[1] == fi],
                      key=lambda r: (r[0], r[2]))
        n = len(rows)
        first = rows[0]
        meta = f"{n} upcoming session{'s' if n != 1 else ''}"
        delta = first[0] - di
        rel = "Today" if delta == 0 else "Tomorrow" if delta == 1 else ""
        return meta + " \u00b7 next " + (rel + " " if rel else "") + clock_text(first[2])

    def expected_stats(end: int) -> dict:
        start = di
        rows = [r for r in upcoming if start <= r[0] < end]
        daily = [0] * (end - start)
        chains = Counter()
        venues = Counter()
        for day_i, fi, minute, ci in rows:
            daily[day_i - start] += 1
            c = bundle["cinemas"][ci]
            chains[c[1] or "Independent"] += 1
            venues[c[0] or "Unknown venue"] += 1
        max_day = max(daily) if daily else 0
        if max_day:
            busiest_i = daily.index(max_day)
            busiest = short_day(dates[start + busiest_i])
            note = f"{max_day} session{'s' if max_day != 1 else ''}"
        else:
            busiest, note = "\u2014", "No sessions"
        top_chains = sorted(chains.items(),
                            key=lambda kv: (-kv[1], kv[0].lower()))[:5]
        top_venues = sorted(venues.items(),
                            key=lambda kv: (-kv[1], kv[0].lower()))[:5]
        return {
            "total": len(rows),
            "films": len({r[1] for r in rows}),
            "cinemas": len({r[3] for r in rows}),
            "busiest": busiest,
            "note": note,
            "daily": daily,
            "daily_names": [short_day(dates[start + i]) for i in range(end - start)],
            "chains": top_chains,
            "venues": top_venues,
            "max_day": max_day,
        }

    server, base = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})

            # IMAX guide.
            page.goto(base + "#/imax", wait_until="networkidle")
            page.wait_for_selector(".imax-card")
            guide = page.evaluate(
                "() => ({cards: document.querySelectorAll('.imax-card').length,"
                " title: document.querySelector('h1')?.textContent || '',"
                " best: [...document.querySelectorAll('.imax-tag.is-best')].map(e => e.textContent),"
                " specs: document.querySelectorAll('.imax-card .imax-specs dt').length,"
                " sources: document.querySelectorAll('.imax-sources a[target=_blank]').length,"
                " filters: getComputedStyle(document.querySelector('.filters')).display,"
                " chip: !!document.querySelector('[data-filter=imax-go]')})")
            check(guide["cards"] == len(imax), f"IMAX guide renders every venue ({guide['cards']})")
            check("IMAX" in guide["title"], f"IMAX page has its own title ({guide['title']!r})")
            check(guide["best"] == ["Largest screen"], "IMAX guide marks the largest screen")
            check(guide["specs"] >= 4 * len(imax), f"IMAX cards show specs ({guide['specs']} rows)")
            check(guide["sources"] >= len(imax), "IMAX cards cite source links")
            check(guide["filters"] == "none", "IMAX guide hides the day filter bar")
            check(guide["chip"], "IMAX guide offers Show IMAX sessions")

            # The IMAX guide CTA turns the filter on and opens today.
            page.click("[data-filter=imax-go]")
            page.wait_for_function(
                "() => location.hash === '#/day/' + %r && "
                "document.querySelector('.chip[data-filter=imax]')"
                "?.getAttribute('aria-pressed') === 'true' && "
                "document.querySelectorAll('.films .film').length > 0" % today)
            cta = page.evaluate(
                "() => ({pressed: document.querySelector('.chip[data-filter=imax]')"
                "  ?.getAttribute('aria-pressed') || '',"
                " state: window.CINEMELB.state.filters.imax,"
                " films: document.querySelectorAll('.films .film').length,"
                " imaxChip: !!document.querySelector('.chip[data-filter=imax]')})")
            check(cta["imaxChip"] and cta["pressed"] == "true" and cta["state"],
                  f"IMAX CTA presses the IMAX filter ({cta})")
            check(cta["films"] > 0, f"IMAX CTA opens today's IMAX sessions ({cta['films']})")
            page.click(".chip[data-filter=imax]")
            page.wait_for_function(
                "() => document.querySelector('.chip[data-filter=imax]')"
                "?.getAttribute('aria-pressed') === 'false'")
            check(page.evaluate("() => window.CINEMELB.state.filters.imax") is False,
                  "IMAX filter clears again")

            # Filter chip on a day that has both IMAX and non-IMAX films.
            page.goto(base + f"#/day/{filter_date}", wait_until="networkidle")
            page.wait_for_selector(".films .film")
            before = page.evaluate("() => document.querySelectorAll('.films .film').length")
            page.click(".chip[data-filter=imax]")
            page.wait_for_function(
                "() => document.querySelector('.chip[data-filter=imax]')?.getAttribute('aria-pressed') === 'true'")
            after = page.evaluate(
                "() => ({n: document.querySelectorAll('.films .film').length,"
                " pressed: document.querySelector('.chip[data-filter=imax]').getAttribute('aria-pressed')})")
            check(after["pressed"] == "true", "IMAX chip reports pressed")
            check(0 < after["n"] <= before, f"IMAX filter narrows the day ({before} -> {after['n']})")

            # Under the IMAX filter, the widest-screen venue leads venue
            # ordering even when another IMAX venue has an earlier session.
            lead_meta = max(imax, key=lambda v: v.get("screen_width_m") or 0)
            lead_name = lead_meta.get("venue") or ""
            check(any(c[0] == lead_name for c in bundle["cinemas"]),
                  f"fixture: widest IMAX venue {lead_name!r} is in the cinema index")
            lead_idx = next(i for i, c in enumerate(bundle["cinemas"]) if c[0] == lead_name)
            other_idx = next(i for i, c in enumerate(bundle["cinemas"]) if i != lead_idx)
            order_film = upcoming[0][1]
            order_day = len(dates) - 1
            imax_fmt = next(iter(imax_formats))
            template = next(r for r in bundle["screenings"] if r[1] == order_film)
            row_lead = list(template)
            row_lead[0], row_lead[1], row_lead[2], row_lead[3], row_lead[4], row_lead[9] = (
                order_day, order_film, 780, lead_idx, imax_fmt, -1)
            row_other = list(template)
            row_other[0], row_other[1], row_other[2], row_other[3], row_other[4], row_other[9] = (
                order_day, order_film, 600, other_idx, imax_fmt, -1)

            def patch_imax_order(route):
                response = route.fetch()
                data = response.json()
                data["screenings"] = [
                    r for r in data["screenings"]
                    if not (r[0] == order_day and r[1] == order_film)
                ]
                data["screenings"].extend([row_lead, row_other])
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            order_page = browser.new_page(viewport={"width": 390, "height": 844})
            order_page.route("**/data/bundle.json", patch_imax_order)
            order_page.goto(base + f"#/day/{dates[order_day]}", wait_until="networkidle")
            order_page.wait_for_selector(".films .film")
            order_page.click(".chip[data-filter=imax]")
            order_page.wait_for_function(
                "() => document.querySelector('.chip[data-filter=imax]')"
                "?.getAttribute('aria-pressed') === 'true'")
            card_sel = f'.film[data-film="{order_film}"]'
            order_page.wait_for_selector(card_sel)
            order_meta = order_page.locator(card_sel + " .film-meta").inner_text()
            check(lead_name in order_meta, f"IMAX lead is named on the collapsed card ({order_meta!r})")
            order_page.locator(card_sel + " summary").click()
            order_page.wait_for_selector(card_sel + " .film-body .venue")
            order_names = order_page.locator(card_sel).evaluate(
                "el => [...el.querySelectorAll('.film-body .venue .venue-name')]"
                " .map(v => v.textContent.trim())")
            check(order_names and order_names[0] == lead_name and len(order_names) >= 2,
                  f"widest IMAX venue leads venue order ({order_names})")
            order_page.close()

            # Availability badges on the day view (fresh bundle with slots).
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(base + f"#/day/{today}", wait_until="networkidle")
            page.wait_for_selector(".films .film")
            tags = page.evaluate(
                "() => [...document.querySelectorAll('.st-avail')].map(e => e.textContent.trim())")
            check(any(format_prefixed_avail(t) for t in tags),
                  f"availability badges name format before seat wording "
                  f"({len(tags)} tags, sample {tags[:3]})")

            # Film page shows the same availability cue on a limited film.
            row = limited[0]
            film_key = bundle["films"][row[1]][0]
            page.evaluate("() => { location.hash = '#/film/' + %r; }" % quote(film_key))
            page.wait_for_selector(".film-hero")
            open_all_lazy(page)
            page.wait_for_selector(".session-table")
            film_tags = page.evaluate(
                "() => [...document.querySelectorAll('.st-avail')].map(e => e.textContent.trim())")
            check(any(format_prefixed_avail(t) for t in film_tags),
                  f"film page availability badges keep the format prefix "
                  f"({len(film_tags)} tags, sample {film_tags[:3]})")

            # Accessible-only sessions get their own wording (state code 4),
            # with the format named so IMAX and non-IMAX sessions are distinct.
            # Patch one future session in the served bundle so the check is
            # independent of whether today's live data has such a session.
            check(bool(future_avail), "fixture: a future session has availability")
            row = future_avail[0]
            film_key = bundle["films"][row[1]][0]
            access_fmt = formats[imax_fmt]

            def patch_bundle(route):
                response = route.fetch()
                data = response.json()
                slot = len(data["availability"]["rows"])
                data["availability"]["rows"].append([4, 2])
                for candidate in data["screenings"]:
                    if candidate[:4] == row[:4]:
                        candidate[4] = imax_fmt
                        candidate[9] = slot
                        break
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            access_page = browser.new_page(viewport={"width": 390, "height": 844})
            access_page.route("**/data/bundle.json", patch_bundle)
            access_page.goto(base + "#/film/" + quote(film_key), wait_until="networkidle")
            access_page.wait_for_selector(".film-hero")
            open_all_lazy(access_page)
            access_page.wait_for_selector(".session-table")
            access_tags = access_page.evaluate(
                "() => [...document.querySelectorAll('.st-avail.is-access')].map(e => ({"
                " text: e.textContent.trim(),"
                " fmt: e.querySelector('.st-avail-fmt')?.textContent.trim() || '',"
                " imax: !!e.querySelector('.st-avail-fmt.is-imax'),"
                " time: e.closest('.session')?.querySelector('.time')?.textContent.trim() || ''}))")
            check(any(t["text"] == f"{access_fmt} \u00b7 Only accessible seats left"
                      and t["fmt"] == access_fmt and t["imax"] and t["time"]
                      for t in access_tags),
                  f"accessible-only badge names IMAX and its session time "
                  f"({access_tags[:4]})")
            access_page.close()

            # Collapsed scarcity cue names the exact venue/time it means:
            # an earlier venue with 8 left must win over a later venue with 1,
            # and the expanded rows must carry their own per-session badges.
            check(len(bundle["cinemas"]) >= 2 and len(dates) > di + 1,
                  "fixture: two venues and a future day for availability patch")
            avail_day = len(dates) - 1
            avail_film = upcoming[0][1]
            template = next(r for r in bundle["screenings"]
                            if r[1] == avail_film and r[0] > di and r[9] >= 0)
            slot_a = len(bundle["availability"]["rows"])
            slot_b = slot_a + 1
            cin_a, cin_b = 0, 1
            check(bundle["cinemas"][cin_a][0] != bundle["cinemas"][cin_b][0],
                  "fixture: two distinct venue names for availability patch")
            non_imax_fmt = next(i for i, f in enumerate(formats)
                                if f and "imax" not in f.lower())
            imax_label = formats[imax_fmt]
            other_label = formats[non_imax_fmt]
            row_a = list(template)
            row_a[0], row_a[2], row_a[3], row_a[4], row_a[6], row_a[9] = (
                avail_day, 600, cin_a, imax_fmt, 0, slot_a)
            row_b = list(template)
            row_b[0], row_b[2], row_b[3], row_b[4], row_b[6], row_b[9] = (
                avail_day, 900, cin_b, non_imax_fmt, 0, slot_b)

            def patch_two_venues(route):
                response = route.fetch()
                data = response.json()
                data["screenings"] = [
                    r for r in data["screenings"]
                    if not (r[0] == avail_day and r[1] == avail_film)
                ]
                data["screenings"].extend([row_a, row_b])
                data["availability"]["rows"].extend([[1, 8, 3], [1, 1, 5]])
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            avail_page = browser.new_page(viewport={"width": 390, "height": 844})
            avail_page.route("**/data/bundle.json", patch_two_venues)
            avail_page.goto(base + f"#/day/{dates[avail_day]}", wait_until="networkidle")
            card_sel = f'.film[data-film="{avail_film}"]'
            avail_page.wait_for_selector(card_sel)
            cue = avail_page.locator(card_sel + " .film-avail").inner_text()
            name_a, name_b = bundle["cinemas"][cin_a][0], bundle["cinemas"][cin_b][0]
            check(f"{imax_label} \u00b7 Only 8 seats left" in cue
                  and clock_text(600) in cue and name_a in cue
                  and f"Only 1 seat left" not in cue and name_b not in cue,
                  f"collapsed cue names format, earliest scarce venue/time ({cue!r})")
            avail_page.locator(card_sel + " summary").click()
            avail_page.wait_for_selector(card_sel + " .film-body .venue")
            venues = avail_page.locator(card_sel).evaluate(
                "el => [...el.querySelectorAll('.film-body .venue')].map(v => ({"
                " name: v.querySelector('.venue-name')?.textContent.trim() || '',"
                " times: [...v.querySelectorAll('.session-table .time')]"
                "   .map(t => t.textContent.trim()),"
                " tags: [...v.querySelectorAll('.session-table .st-avail')]"
                "   .map(t => ({text: t.textContent.trim(),"
                "     fmt: t.querySelector('.st-avail-fmt')?.textContent.trim() || '',"
                "     imax: !!t.querySelector('.st-avail-fmt.is-imax')}))}))")
            va = next((v for v in venues if name_a in v["name"]), None)
            vb = next((v for v in venues if name_b in v["name"]), None)
            expected_a = (f"{imax_label} \u00b7 Only 8 seats left "
                          f"\u00b7 3 premium seats left")
            expected_b = (f"{other_label} \u00b7 Only 1 seat left "
                          f"\u00b7 5 premium seats left")
            check(va is not None and clock_text(600) in va["times"]
                  and len(va["tags"]) == 1 and va["tags"][0]["text"] == expected_a
                  and va["tags"][0]["fmt"] == imax_label and va["tags"][0]["imax"],
                  f"IMAX scarce row names IMAX and its session ({va})")
            check(vb is not None and clock_text(900) in vb["times"]
                  and len(vb["tags"]) == 1 and vb["tags"][0]["text"] == expected_b
                  and vb["tags"][0]["fmt"] == other_label
                  and not vb["tags"][0]["imax"],
                  f"non-IMAX scarce row stays distinct from IMAX ({vb})")
            avail_page.close()

            # Premium seats can be visible even when ordinary seats are
            # available (state 0): the premium suffix still carries its format prefix.
            prem_row = future_avail[0]
            prem_film_key = bundle["films"][prem_row[1]][0]

            def patch_premium_only(route):
                response = route.fetch()
                data = response.json()
                slot = len(data["availability"]["rows"])
                data["availability"]["rows"].append([0, 100, 7])
                for candidate in data["screenings"]:
                    if candidate[:4] == prem_row[:4]:
                        candidate[9] = slot
                        break
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            prem_page = browser.new_page(viewport={"width": 390, "height": 844})
            prem_page.route("**/data/bundle.json", patch_premium_only)
            prem_page.goto(base + "#/film/" + quote(prem_film_key), wait_until="networkidle")
            prem_page.wait_for_selector(".film-hero")
            open_all_lazy(prem_page)
            prem_page.wait_for_selector(".session-table")
            prem_tags = prem_page.evaluate(
                "() => [...document.querySelectorAll('.st-avail')].map(e => e.textContent.trim())")
            check(any("7 premium seats left" in t for t in prem_tags),
                  f"state 0 premium-only badge renders on the film page ({prem_tags[:4]})")
            prem_page.close()

            # D-043 / AC-061: genre filter narrows the day, resets cleanly,
            # escapes labels, and applies on the film route too.
            genre_page = browser.new_page(viewport={"width": 390, "height": 844})
            genre_page.goto(base + f"#/day/{today}", wait_until="networkidle")
            genre_page.wait_for_selector(".films .film")
            genre_pick = genre_page.evaluate(
                "() => { const S = window.CINEMELB.state;"
                " const cards = [...document.querySelectorAll('.films .film')]"
                "   .map(c => +c.dataset.film);"
                " const counts = {};"
                " for (const fi of cards) for (const raw of (S.films[fi][5] || [])) {"
                "   const k = String(raw).trim(); if (!k) continue;"
                "   const key = k.toLowerCase();"
                "   if (!counts[key]) counts[key] = {label: k, n: 0};"
                "   counts[key].n++; }"
                " const pick = Object.values(counts)"
                "   .filter(x => x.n > 0 && x.n < cards.length)"
                "   .sort((a, b) => b.n - a.n || a.label.localeCompare(b.label))[0];"
                " return {pick: pick ? pick.label : '', n: pick ? pick.n : 0,"
                "   total: cards.length,"
                "   aria: document.getElementById('genre')?.getAttribute('aria-label') || '',"
                "   options: document.querySelectorAll('#genre option').length,"
                "   scroll: document.documentElement.scrollWidth"
                "     <= document.documentElement.clientWidth + 1}; }")
            check(genre_pick["aria"] == "Filter by genre"
                  and genre_pick["options"] > 1 and genre_pick["scroll"],
                  f"genre select is labelled and fits ({genre_pick})")
            check(genre_pick["pick"] and genre_pick["n"] < genre_pick["total"],
                  f"fixture: today has a genre that narrows films ({genre_pick})")
            genre_page.click("#filter-toggle")
            genre_page.select_option("#genre", genre_pick["pick"])
            genre_page.wait_for_function(
                "() => window.CINEMELB.state.filters.genre !== ''")
            genre_page.wait_for_timeout(60)
            narrowed = genre_page.evaluate(
                "want => { const S = window.CINEMELB.state;"
                " const cards = [...document.querySelectorAll('.films .film')]"
                "   .map(c => +c.dataset.film);"
                " const allMatch = cards.every(fi => (S.films[fi][5] || [])"
                "   .some(g => String(g).trim().toLowerCase() === want.toLowerCase()));"
                " return {n: cards.length, allMatch: allMatch,"
                "   clear: !!document.querySelector('[data-clear]'),"
                "   state: S.filters.genre}; }", genre_pick["pick"])
            check(narrowed["n"] == genre_pick["n"] and narrowed["allMatch"],
                  f"genre filter keeps only matching films "
                  f"({narrowed['n']}/{genre_pick['n']}, {narrowed})")
            check(narrowed["clear"] and narrowed["state"] == genre_pick["pick"],
                  "genre filter shows Clear and stores its state")
            genre_page.set_viewport_size({"width": 320, "height": 844})
            genre_page.wait_for_timeout(60)
            check(genre_page.evaluate(
                "() => document.documentElement.scrollWidth"
                " <= document.documentElement.clientWidth + 1"),
                  "320px genre filter adds no horizontal scroll")
            genre_page.set_viewport_size({"width": 390, "height": 844})
            genre_page.click("[data-clear]")
            genre_page.wait_for_function(
                "() => window.CINEMELB.state.filters.genre === ''")
            check(genre_page.evaluate(
                "() => document.querySelectorAll('.films .film').length")
                  == genre_pick["total"],
                  "Clear resets the genre filter")
            # Film route: a non-matching genre empties the session list.
            film_idx = genre_page.evaluate(
                "() => +document.querySelector('.films .film').dataset.film")
            genre_page.goto(
                base + "#/film/" + quote(bundle["films"][film_idx][0]),
                wait_until="networkidle")
            genre_page.wait_for_selector(".film-hero")
            nonmatch = genre_page.evaluate(
                "key => { const S = window.CINEMELB.state;"
                " const fi = S.films.findIndex(f => f[0] === key);"
                " const gs = (S.films[fi][5] || [])"
                "   .map(g => String(g).trim().toLowerCase());"
                " const opts = [...document.querySelectorAll('#genre option')]"
                "   .map(o => o.value).filter(Boolean);"
                " return opts.find(o => !gs.includes(o.toLowerCase())) || ''; }",
                bundle["films"][film_idx][0])
            check(bool(nonmatch), "fixture: a genre excludes the film")
            genre_page.select_option("#genre", nonmatch)
            genre_page.wait_for_function(
                "() => (document.querySelector('.empty h2')?.textContent || '')"
                ".includes('No sessions match those filters')")
            empty = genre_page.evaluate(
                "() => ({tables: document.querySelectorAll('.session-table').length,"
                " empty: document.querySelector('.empty h2')?.textContent.trim() || ''})")
            check(empty["tables"] == 0 and "No sessions match those filters" in empty["empty"],
                  f"film route applies the genre filter ({empty})")
            genre_page.close()

            # D-042 / AC-059: Trending views and their exact contracts.
            fixed_midnight = datetime.combine(
                date.fromisoformat(today), dtime(0, 0),
                tzinfo=ZoneInfo("Australia/Melbourne"))
            trend_page = browser.new_page(viewport={"width": 390, "height": 844})
            trend_page.clock.install(time=fixed_midnight)
            trend_page.goto(base + "#/trending", wait_until="networkidle")
            trend_page.wait_for_selector("#main h1")
            # Match the page's Intl order for all-upcoming: Python's codepoint
            # sort differs from localeCompare for accents and punctuation.
            expected_views["all"] = trend_page.evaluate(
                "items => items.sort((a, b) => b[2] - a[2]"
                " || a[1].toLowerCase().localeCompare(b[1].toLowerCase())"
                " || a[0].localeCompare(b[0])).map(x => x[0])",
                [[key_by_film[i], title_by_film[i], upcoming_counts[i]]
                 for i in upcoming_counts])

            def trend_state(hash_: str) -> dict:
                trend_page.evaluate("h => { location.hash = h; }", hash_)
                trend_page.wait_for_timeout(60)
                trend_page.wait_for_function(
                    "() => (document.querySelector('#main h1')?.textContent || '')"
                    ".includes('Trending')")
                return trend_page.evaluate(
                    "() => { const main = document.getElementById('main');"
                    " const vis = sel => { const el = document.querySelector(sel);"
                    "   return !!(el && el.getClientRects().length); };"
                    " const active = main.querySelector('.subnav [aria-current=\"page\"]');"
                    " return {title: document.title,"
                    "   h1: main.querySelector('h1')?.textContent.trim() || '',"
                    "   active: active ? active.getAttribute('aria-label') || '' : '',"
                    "   cards: [...main.querySelectorAll('.trend-item')].map(li => ({"
                    "     href: li.querySelector('a.trend-card')?.getAttribute('href') || '',"
                    "     title: li.querySelector('.trend-title')?.textContent.trim() || '',"
                    "     rank: li.querySelector('.trend-rank')?.textContent.trim() || '',"
                    "     meta: li.querySelector('.trend-meta')?.textContent.trim() || '',"
                    "     thumb: !!li.querySelector('a.trend-card .trend-thumb'),"
                    "     badges: li.querySelectorAll('.trend-body .pbadge').length})),"
                    "   empty: main.querySelector('.empty h2')?.textContent.trim() || '',"
                    "   nav: document.querySelector('#page-nav [aria-current=\"page\"]')"
                    "     ?.textContent.trim() || '',"
                    "   rail: vis('#rail'), filters: vis('#filters'),"
                    "   nearbar: vis('#nearbar')}; }")

            def js_encode(value: str) -> str:
                return quote(value, safe="!'()*-._~")

            check(1 <= len(ranks) <= 15
                  and sorted(ranks.values()) == list(range(1, len(ranks) + 1)),
                  f"fixture: bundle trending ranks are gapless 1..N<=15 ({ranks})")
            expected_badges = {k: (1 if 1 <= ranks.get(k, 0) <= 5 else 0)
                               + (1 if k in (bundle.get("new") or []) else 0)
                               for k in set(expected_views["all"])}
            for view, hash_, active_label in (
                ("trending", "#/trending", "Trending"),
                ("new", "#/trending?view=new", "New this week"),
                ("all", "#/trending?view=all", "All upcoming"),
            ):
                state = trend_state(hash_)
                keys = expected_views[view]
                got_keys = [c["href"].removeprefix("#/film/") for c in state["cards"]]
                check(state["title"] == "Trending in Melbourne \u2014 cinemelb"
                      and state["h1"] == "Trending in Melbourne",
                      f"trending/{view}: exact title and h1 ({state['title']!r}, {state['h1']!r})")
                check(state["active"] == active_label,
                      f"trending/{view}: subnav marks {active_label} ({state['active']!r})")
                check(got_keys == [js_encode(k) for k in keys],
                      f"trending/{view}: card order and only upcoming films ({len(got_keys)}/{len(keys)})")
                check(len(state["cards"]) == len(keys),
                      f"trending/{view}: every expected card renders ({len(state['cards'])}/{len(keys)})")
                check(all(c["rank"] == f"#{i + 1}" for i, c in enumerate(state["cards"])),
                      f"trending/{view}: ranks run #1..#n")
                check(all(c["thumb"] for c in state["cards"]),
                      f"trending/{view}: every card has the poster tile")
                check(all(c["title"] == title_by_film[film_by_key[k]]
                          for c, k in zip(state["cards"], keys)),
                      f"trending/{view}: titles match the bundle")
                check(all(c["meta"] == expected_meta(k)
                          for c, k in zip(state["cards"], keys)),
                      f"trending/{view}: meta states upcoming count and next time")
                check(all(c["badges"] == expected_badges.get(k, 0)
                          for c, k in zip(state["cards"], keys)),
                      f"trending/{view}: film badges match rank/new membership")
                check(not state["rail"] and not state["filters"] and not state["nearbar"],
                      f"trending/{view}: day chrome hidden")
                check(state["nav"] == "Trending",
                      f"trending/{view}: page nav marks Trending ({state['nav']!r})")
                check(state["empty"] == "",
                      f"trending/{view}: no empty state when cards exist")
            past_only = [k for k, fi in film_by_key.items()
                         if upcoming_counts.get(fi, 0) == 0]
            if past_only:
                check(all(k not in expected_views[v] for v in expected_views
                          for k in past_only),
                      f"fixture: {len(past_only)} past-only film(s) excluded from all views")

            # Unknown query values fall back to the default view/window.
            fallback_trend = trend_state("#/trending?view=bogus")
            check(fallback_trend["active"] == "Trending"
                  and [c["href"].removeprefix("#/film/") for c in fallback_trend["cards"]]
                  == [js_encode(k) for k in expected_views["trending"]],
                  "trending: unknown view falls back to Trending")

            # Deterministic 16-rank fixture: client caps at 15 cards, pills
            # stay top five only, and rank 6 carries no pill anywhere.
            rank_keys = expected_views["all"][:16]
            check(len(rank_keys) == 16, "fixture: at least 16 upcoming films")
            patched_ranks = {k: i + 1 for i, k in enumerate(rank_keys)}

            def patch_ranks(route):
                response = route.fetch()
                data = response.json()
                data["trending"] = patched_ranks
                data["new"] = []
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            rank_page = browser.new_page(viewport={"width": 390, "height": 844})
            rank_page.route("**/data/bundle.json", patch_ranks)
            rank_page.goto(base + "#/trending", wait_until="networkidle")
            rank_page.wait_for_selector(".trend-item")
            capped = rank_page.evaluate(
                "() => [...document.querySelectorAll('.trend-item')].map(li => ({"
                " href: li.querySelector('a.trend-card')?.getAttribute('href') || '',"
                " rank: li.querySelector('.trend-rank')?.textContent.trim() || '',"
                " badges: [...li.querySelectorAll('.pbadge')]"
                "   .map(b => b.textContent.trim())}))")
            check(len(capped) == 15
                  and [c["href"].removeprefix("#/film/") for c in capped]
                  == [js_encode(k) for k in rank_keys[:15]]
                  and [c["rank"] for c in capped]
                  == [f"#{i + 1}" for i in range(15)],
                  f"trending: client caps display at 15 ranked cards ({len(capped)})")
            check(capped[0]["badges"] == ["Trending #1"]
                  and all(len(c["badges"]) == 0 for c in capped[5:]),
                  f"trending: pills stay top five only ({capped[:7]})")
            rank_page.goto(base + "#/film/" + quote(rank_keys[5]),
                           wait_until="networkidle")
            rank_page.wait_for_selector(".film-hero")
            check(rank_page.evaluate(
                "() => document.querySelectorAll('.film-hero .pbadge-trending').length")
                  == 0, "rank 6 carries no pill on the film hero")
            rank_page.goto(base + "#/film/" + quote(rank_keys[0]),
                           wait_until="networkidle")
            rank_page.wait_for_selector(".film-hero")
            check(rank_page.evaluate(
                "() => [...document.querySelectorAll('.film-hero .pbadge')]"
                ".map(b => b.textContent.trim())") == ["Trending #1"],
                  "rank 1 carries its pill on the film hero")
            rank_page.close()

            # Seat maps: compact layouts open inline from sessions that have one.
            # Choose a film with a Hoyts or IMAX map from the built bundle.
            map_refs = (bundle.get("seat_maps") or {}).get("sessions") or {}
            map_layouts = (bundle.get("seat_maps") or {}).get("layouts") or []
            map_film = None
            for screening in bundle["screenings"]:
                key = f"{screening[3]},{screening[1]},{screening[0]},{screening[2]},{screening[8]}"
                if key in map_refs and map_refs[key][0] < len(map_layouts):
                    map_film = bundle["films"][screening[1]][0]
                    break
            check(map_film is not None, "fixture: at least one session carries a seat map")
            map_page = browser.new_page(viewport={"width": 390, "height": 844})
            map_page.goto(base + "#/film/" + quote(map_film), wait_until="networkidle")
            open_all_lazy(map_page)
            map_page.wait_for_selector(".session-table")
            map_page.wait_for_function(
                "() => document.querySelectorAll('.st-map-btn').length > 0")
            map_info = map_page.evaluate(
                "() => ({buttons: document.querySelectorAll('.st-map-btn').length,"
                " maps: window.CINEMELB.state.seatMaps.sessions,"
                " rows: window.CINEMELB.state.rowMapLayout.length,"
                " allocated: [...window.CINEMELB.state.rowMapLayout]"
                "   .filter(v => v >= 0).length})")
            check(map_info["buttons"] >= 1 and map_info["allocated"] >= map_info["buttons"],
                  f"seat maps: mapped sessions expose toggles ({map_info['buttons']} buttons, "
                  f"{map_info['allocated']} rows)")
            btn = map_page.locator(".st-map-btn").first
            panel_id = btn.get_attribute("aria-controls")
            btn.click()
            map_page.wait_for_selector("#" + panel_id + " .seat-map")
            map_state = map_page.evaluate(
                "id => { const b = document.querySelector('[aria-controls=\"' + id + '\"]');"
                " const p = document.getElementById(id);"
                " const m = p.querySelector('.seat-map');"
                " const cells = m.querySelector('.seat-map-scroll').querySelectorAll('.seat').length;"
                " const gap = m.querySelectorAll('.seat-gap').length;"
                " return {expanded: b.getAttribute('aria-expanded'),"
                "  hidden: p.hidden, rendered: p.querySelector('td').getAttribute('data-rendered'),"
                "  rows: m.querySelectorAll('.seat-map-line').length,"
                "  cells, gap, count: m.querySelector('.seat-map-counts').textContent.trim(),"
                "  legend: m.querySelector('.seat-map-legend').textContent.trim(),"
                "  aria: m.querySelector('.seat-map-scroll').getAttribute('aria-label'),"
                "  tabbableSeats: m.querySelectorAll('.seat-map .seat:not([aria-hidden])').length,"
                "  width: m.querySelector('.seat-map-scroll').clientWidth,"
                "  scroll: m.querySelector('.seat-map-scroll').scrollWidth}; }",
                panel_id)
            check(map_state["expanded"] == "true" and map_state["hidden"] is False
                  and map_state["rendered"] == "1" and map_state["rows"] > 0
                  and map_state["cells"] > map_state["gap"],
                  f"seat maps: button opens an inline seat map ({map_state['rows']} rows)")
            expected_seats = map_state["cells"] - map_state["gap"]
            check(str(expected_seats) in map_state["count"] and "seats" in map_state["count"],
                  f"seat maps: visible count matches cells ({map_state['count']})")
            check("Available" in map_state["legend"] and "Unavailable" in map_state["legend"]
                  and ("Wheelchair space" in map_state["legend"]
                       or "Standard" in map_state["legend"]),
                  "seat maps: legend names seat types and states")
            check("Seat map" in map_state["aria"] and "seats" in map_state["aria"],
                  f"seat maps: grid has a textual image label ({map_state['aria'][:60]!r})")
            check(map_state["tabbableSeats"] == 0, "seat maps: seats add no tab stops")
            check(map_state["width"] > 0 and (map_state["width"] >= 320
                                              and map_state["width"] <= 390),
                  f"seat maps: map stays inside the phone layout ({map_state['width']}px)")
            btn.click()
            check(btn.get_attribute("aria-expanded") == "false"
                  and map_page.evaluate("id => document.getElementById(id).hidden", panel_id),
                  "seat maps: button collapses the map")
            btn.click()
            check(btn.get_attribute("aria-expanded") == "true"
                  and map_page.locator("#" + panel_id + " .seat-map").count() == 1,
                  "seat maps: reopening reuses the rendered map")
            map_page.close()

            # D-042 / AC-060: Stats windows and their exact contract.
            def stat_state(hash_: str) -> dict:
                trend_page.evaluate("h => { location.hash = h; }", hash_)
                trend_page.wait_for_timeout(60)
                trend_page.wait_for_function(
                    "() => (document.querySelector('#main h1')?.textContent || '')"
                    ".includes('Melbourne cinema stats')")
                return trend_page.evaluate(
                    "() => { const main = document.getElementById('main');"
                    " const vis = sel => { const el = document.querySelector(sel);"
                    "   return !!(el && el.getClientRects().length); };"
                    " return {title: document.title,"
                    "   h1: main.querySelector('h1')?.textContent.trim() || '',"
                    "   active: main.querySelector('.subnav [aria-current=\"page\"]')"
                    "     ?.getAttribute('aria-label') || '',"
                    "   cards: [...main.querySelectorAll('.stat-card')].map(c => ({"
                    "     label: c.querySelector('.stat-label')?.textContent.trim() || '',"
                    "     value: c.querySelector('.stat-value')?.textContent.trim() || '',"
                    "     note: c.querySelector('.stat-note')?.textContent.trim() || ''})),"
                    "   sections: [...main.querySelectorAll('.stats-section')].map(sec => ({"
                    "     h2: sec.querySelector('h2')?.textContent.trim() || '',"
                    "     rows: [...sec.querySelectorAll('.stat-row')].map(row => ({"
                    "       name: row.querySelector('.stat-name')?.textContent.trim() || '',"
                    "       href: row.querySelector('.stat-name')?.getAttribute('href') || '',"
                    "       count: row.querySelector('.stat-count')?.textContent.trim() || '',"
                    "       bar: row.querySelector('.stat-bar > span')?.style.width || ''}))})),"
                    "   empty: main.querySelector('.empty h2')?.textContent.trim() || '',"
                    "   nav: document.querySelector('#page-nav [aria-current=\"page\"]')"
                    "     ?.textContent.trim() || '',"
                    "   rail: vis('#rail'), filters: vis('#filters'),"
                    "   nearbar: vis('#nearbar')}; }")

            def js_pct(count: int, total: int) -> str:
                pct = 0 if total <= 0 else max(0, min(100, int(count / total * 100 + 0.5)))
                return f"{pct}%"

            def check_stats(state: dict, exp: dict, window: str, hash_: str) -> None:
                check(state["title"] == "Melbourne cinema stats \u2014 cinemelb"
                      and state["h1"] == "Melbourne cinema stats",
                      f"stats/{window}: exact title and h1 ({state['title']!r}, {state['h1']!r})")
                labels = ["Upcoming sessions", "Films on screen",
                          "Cinemas open", "Busiest day"]
                expected_cards = [
                    (labels[0], f"{exp['total']:,}", "Sessions in this range"),
                    (labels[1], f"{exp['films']:,}", "Distinct films"),
                    (labels[2], f"{exp['cinemas']:,}", "Venues with sessions"),
                    (labels[3], exp["busiest"], exp["note"]),
                ]
                got_cards = [(c["label"], c["value"], c["note"]) for c in state["cards"]]
                check(got_cards == expected_cards,
                      f"stats/{window}: four metric cards match the bundle ({got_cards})")
                check([s["h2"] for s in state["sections"]]
                      == ["Sessions by day", "Top chains", "Top venues"],
                      f"stats/{window}: section headings match")
                daily = state["sections"][0]["rows"] if len(state["sections"]) > 0 else []
                check(len(daily) == len(exp["daily"]),
                      f"stats/{window}: one daily row per date in range ({len(daily)}/{len(exp['daily'])})")
                check([r["name"] for r in daily] == exp["daily_names"]
                      and all(r["count"] == f"{n:,}" for r, n in zip(daily, exp["daily"]))
                      and all(r["bar"] == js_pct(n, exp["max_day"] or 1)
                              for r, n in zip(daily, exp["daily"])),
                      f"stats/{window}: daily names, counts and bars match")
                check(all(r["href"] == "#/day/" + dates[di + i]
                          for i, r in enumerate(daily)),
                      f"stats/{window}: each daily row links to its day")
                for sec_i, (expected_top, max_key) in enumerate((
                    (exp["chains"], "chains"), (exp["venues"], "venues")
                ), start=1):
                    rows = state["sections"][sec_i]["rows"] if len(state["sections"]) > sec_i else []
                    top_total = expected_top[0][1] if expected_top else 1
                    check([(r["name"], r["count"]) for r in rows]
                          == [(name, f"{count:,}") for name, count in expected_top],
                          f"stats/{window}: {max_key} top 5 ordering matches")
                    check(all(r["bar"] == js_pct(count, top_total)
                              for r, (_, count) in zip(rows, expected_top)),
                          f"stats/{window}: {max_key} bars scale to the top row")
                check(not state["rail"] and not state["filters"] and not state["nearbar"],
                      f"stats/{window}: day chrome hidden")
                check(state["nav"] == "Stats",
                      f"stats/{window}: page nav marks Stats ({state['nav']!r})")
                check(state["empty"] == "",
                      f"stats/{window}: no empty state when sessions exist")

            stats_windows = [
                ("7d", "#/stats", min(len(dates), di + 7)),
                ("30d", "#/stats?window=30d", min(len(dates), di + 30)),
                ("all", "#/stats?window=all", len(dates)),
            ]
            expected_stats_cache = {}
            for window, hash_, end in stats_windows:
                exp = expected_stats(end)
                expected_stats_cache[window] = exp
                state = stat_state(hash_)
                check(state["active"] == {"7d": "7 days", "30d": "30 days",
                                          "all": "All upcoming"}[window],
                      f"stats/{window}: subnav marks the active window ({state['active']!r})")
                check_stats(state, exp, window, hash_)
            fallback_stats = stat_state("#/stats?window=2y")
            check(fallback_stats["active"] == "7 days"
                  and fallback_stats["cards"][0]["value"]
                  == f"{expected_stats_cache['7d']['total']:,}",
                  "stats: unknown window falls back to 7 days")

            # Seating tracking: every cinema row shows derived features or an
            # honest unknown; venue pages repeat them and mark live seat maps.
            seating_data = bundle["seating"]
            seat_features = [f[0] for f in seating_data["features"]]
            seat_labels = {f[0]: f[1] for f in seating_data["features"]}
            filled = [
                (i, [seat_labels[seat_features[k]] for k in row])
                for i, row in enumerate(seating_data["cinemas"]) if row
            ]
            unknown = [i for i, row in enumerate(seating_data["cinemas"]) if not row]
            check(bool(filled) and bool(unknown),
                  f"seating: bundle has tracked and unknown cinemas "
                  f"({len(filled)}/{len(seating_data['cinemas'])})")
            map_cinemas = {
                int(str(key).split(",", 1)[0])
                for key in bundle.get("seat_maps", {}).get("sessions", {})
            }
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(base + "#/cinemas", wait_until="networkidle")
            page.wait_for_selector(".cine")
            rows = page.evaluate(
                "() => [...document.querySelectorAll('.cine')].map(r => ({"
                "  name: r.querySelector('.cine-name')?.textContent.trim() || '',"
                "  tags: [...r.querySelectorAll('.cine-seating .seat-tag')]"
                "    .map(e => e.textContent.trim()),"
                "  none: r.querySelector('.cine-seating .seat-none')?.textContent.trim() || ''"
                "}))")
            by_name = {r["name"]: r for r in rows}
            check(len(rows) == len(seating_data["cinemas"]),
                  f"seating: cinema index renders every cinema ({len(rows)})")
            check(all(
                by_name.get(bundle["cinemas"][i][0], {}).get("tags") == labels
                and not by_name.get(bundle["cinemas"][i][0], {}).get("none")
                for i, labels in filled),
                f"seating: filled cinema rows match the bundle ({len(filled)})")
            check(all(
                not by_name.get(bundle["cinemas"][i][0], {}).get("tags")
                and by_name.get(bundle["cinemas"][i][0], {}).get("none")
                == "No seating details published"
                for i in unknown),
                f"seating: unknown cinema rows say so ({len(unknown)})")
            check(page.evaluate(
                "() => document.documentElement.scrollWidth"
                " <= document.documentElement.clientWidth"),
                "seating: cinema index fits the 390px viewport")

            sample_idx, sample_labels = filled[0]
            sample_name = bundle["cinemas"][sample_idx][0]
            page.goto(base + "#/cinema/" + quote(sample_name),
                      wait_until="networkidle")
            page.wait_for_selector(".cinema-seating")
            venue = page.evaluate(
                "() => ({tags: [...document.querySelectorAll("
                "  '.cinema-seating .seat-tag')].map(e => e.textContent.trim()),"
                "  note: document.querySelector('.cinema-seating-note')?.textContent.trim() || '',"
                "  scroll: document.documentElement.scrollWidth,"
                "  client: document.documentElement.clientWidth})")
            expected = list(sample_labels)
            if sample_idx in map_cinemas:
                expected.append("Live seat map")
            check(venue["tags"] == expected,
                  f"seating: venue page repeats its features ({sample_name}: {venue['tags']})")
            check("seat maps" in venue["note"].lower(),
                  f"seating: venue page explains the source ({venue['note']!r})")
            check(venue["scroll"] <= venue["client"],
                  f"seating: venue page fits 390px ({venue['scroll']}/{venue['client']})")

            unknown_idx = unknown[0]
            unknown_name = bundle["cinemas"][unknown_idx][0]
            page.goto(base + "#/cinema/" + quote(unknown_name),
                      wait_until="networkidle")
            page.wait_for_selector(".cinema-seating")
            unknown_text = page.evaluate(
                "() => document.querySelector('.cinema-seating .seat-none')?.textContent.trim() || ''")
            check(unknown_text == "No seating details published",
                  f"seating: unknown venue page uses fallback ({unknown_name})")
            page.close()

            # Zero-upcoming fixture: every screening is moved to today at 00:00,
            # so with a noon clock every row is past and both new pages empty.
            zero_page = browser.new_page(viewport={"width": 390, "height": 844})
            zero_page.clock.install(time=datetime.combine(
                date.fromisoformat(today), dtime(12, 0),
                tzinfo=ZoneInfo("Australia/Melbourne")))

            def patch_zero(route):
                response = route.fetch()
                data = response.json()
                for candidate in data["screenings"]:
                    candidate[0] = di
                    candidate[2] = 0
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data))

            zero_page.route("**/data/bundle.json", patch_zero)
            zero_page.goto(base + "#/trending?view=all", wait_until="networkidle")
            zero_page.wait_for_function("() => !!document.querySelector('#main h1')")
            for hash_, active_label in (
                ("#/trending", "Trending"),
                ("#/trending?view=new", "New this week"),
                ("#/trending?view=all", "All upcoming"),
            ):
                zero_page.evaluate("h => { location.hash = h; }", hash_)
                zero_page.wait_for_timeout(60)
                z = zero_page.evaluate(
                    "() => { const main = document.getElementById('main');"
                    " return {cards: main.querySelectorAll('.trend-item').length,"
                    "  empty: main.querySelector('.empty h2')?.textContent.trim() || '',"
                    "  active: main.querySelector('.subnav [aria-current=\"page\"]')"
                    "    ?.getAttribute('aria-label') || ''}; }")
                check(z["cards"] == 0 and z["empty"] == "No upcoming screenings"
                      and z["active"] == active_label,
                      f"zero fixture trending/{active_label}: empty state ({z})")
            for hash_, days in (("#/stats", min(len(dates), di + 7) - di),
                                ("#/stats?window=30d", min(len(dates), di + 30) - di),
                                ("#/stats?window=all", len(dates) - di)):
                zero_page.evaluate("h => { location.hash = h; }", hash_)
                zero_page.wait_for_timeout(60)
                z = zero_page.evaluate(
                    "() => { const main = document.getElementById('main');"
                    " return {cards: [...main.querySelectorAll('.stat-card')].map(c => ({"
                    "    label: c.querySelector('.stat-label')?.textContent.trim() || '',"
                    "    value: c.querySelector('.stat-value')?.textContent.trim() || '',"
                    "    note: c.querySelector('.stat-note')?.textContent.trim() || ''})),"
                    "  empty: main.querySelector('.empty h2')?.textContent.trim() || '',"
                    "  daily: [...main.querySelectorAll('.stats-section')[0]"
                    "    .querySelectorAll('.stat-row')].map(r => ({"
                    "      count: r.querySelector('.stat-count')?.textContent.trim() || '',"
                    "      bar: r.querySelector('.stat-bar > span')?.style.width || ''})),"
                    "  sections: [...main.querySelectorAll('.stats-section')].map("
                    "    sec => sec.querySelectorAll('.stat-row').length)}; }")
                check([(c["label"], c["value"]) for c in z["cards"][:3]]
                      == [("Upcoming sessions", "0"), ("Films on screen", "0"),
                          ("Cinemas open", "0")]
                      and z["cards"][3]["value"] == "\u2014"
                      and z["cards"][3]["note"] == "No sessions",
                      f"zero fixture stats {hash_}: zero cards and em dash ({z['cards']})")
                check(z["empty"] == "No sessions in this range",
                      f"zero fixture stats {hash_}: empty heading ({z['empty']!r})")
                check(len(z["daily"]) == days
                      and all(r["count"] == "0" and r["bar"] == "0%" for r in z["daily"]),
                      f"zero fixture stats {hash_}: daily zero rows ({len(z['daily'])}/{days})")
                check(z["sections"][1:] == [0, 0],
                      f"zero fixture stats {hash_}: no top chain/venue rows ({z['sections']})")
            zero_page.close()
            trend_page.close()

            browser.close()
    finally:
        server.shutdown()

    return report()


if __name__ == "__main__":
    sys.exit(main())
