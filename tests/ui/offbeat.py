"""DOM checks for the Offbeat guide, data freshness and GitHub usage panel.

Run: uv run python tests/ui/offbeat.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date, datetime, time
from urllib.parse import unquote
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from harness import DIST, check, load_bundle, report, serve

TZ = ZoneInfo("Australia/Melbourne")


def main() -> int:
    bundle = load_bundle()
    today = date.today().isoformat()
    check(today in bundle["dates"], f"fixture: today {today} is in the bundle")
    independent = {c[0] for c in bundle["cinemas"] if "independent" in c[5]}
    usage = bundle.get("usage")
    check(bool(usage) and usage.get("source") == "github",
          "fixture: bundle carries a GitHub usage snapshot")
    check(bool(independent), f"fixture: bundle has independent venues ({len(independent)})")

    fixed_noon = datetime.combine(date.fromisoformat(today), time(12, 0), tzinfo=TZ)

    # Expected seven-day programme per independent venue at the fixed noon clock.
    expected_week = defaultdict(lambda: defaultdict(list))
    today_idx = bundle["dates"].index(today)
    for row in bundle["screenings"]:
        date_idx, film_idx, minute, venue_idx = row[0], row[1], row[2], row[3]
        cinema = bundle["cinemas"][venue_idx]
        if "independent" not in cinema[5]:
            continue
        if date_idx < today_idx or date_idx > today_idx + 6:
            continue
        if date_idx == today_idx and minute < 12 * 60:
            continue
        expected_week[cinema[0]][bundle["dates"][date_idx]].append(
            (minute, film_idx, bundle["films"][film_idx][1]))
    for days in expected_week.values():
        for entries in days.values():
            entries.sort()

    # Expected film-first views at the fixed noon clock: Offbeat covers the
    # next seven days at independent cinemas; Retro covers every upcoming
    # screening of a film whose bundle retro flag is set.
    def expected_films(accept):
        rows_by_film = defaultdict(list)
        for row in bundle["screenings"]:
            date_idx, film_idx, minute, venue_idx = row[0], row[1], row[2], row[3]
            if date_idx < today_idx:
                continue
            if date_idx == today_idx and minute < 12 * 60:
                continue
            film = bundle["films"][film_idx]
            cinema = bundle["cinemas"][venue_idx]
            if not accept(date_idx, film, cinema):
                continue
            rows_by_film[film_idx].append((date_idx, minute, venue_idx, cinema[0]))
        out = {}
        for film_idx, rows in rows_by_film.items():
            rows.sort()
            film = bundle["films"][film_idx]
            out[film_idx] = {
                "title": film[1],
                "key": film[0],
                "year": film[2],
                "next": rows[0],
                "cinemas": {r[3] for r in rows},
                "rows": rows,
            }
        return out

    def clock_label(minute):
        hour, mins = divmod(minute, 60)
        suffix = "am" if hour < 12 else "pm"
        hour12 = hour % 12 or 12
        return f"{hour12}{suffix}" if mins == 0 else f"{hour12}:{mins:02d}{suffix}"

    def day_label(date_idx):
        if date_idx == today_idx:
            return "Today"
        if date_idx == today_idx + 1:
            return "Tomorrow"
        d = date.fromisoformat(bundle["dates"][date_idx])
        return f"{d:%a} {d.day} {d:%b}"

    def expected_label(entry):
        next_date, next_minute, _, cinema = entry["next"]
        return (f"{entry['title']} — next {day_label(next_date)} "
                f"at {clock_label(next_minute)} at {cinema}")

    expected_offbeat = expected_films(
        lambda date_idx, film, cinema:
            "independent" in cinema[5] and date_idx <= today_idx + 6)
    expected_retro = expected_films(
        lambda date_idx, film, cinema: film[16] is True)
    check(len(expected_offbeat) > 0 and len(expected_retro) > 0,
          f"fixture: upcoming films exist ({len(expected_offbeat)} offbeat, "
          f"{len(expected_retro)} retro)")

    expected_rooms = defaultdict(lambda: {"films": set(), "sessions": 0})
    for days in expected_week.items():
        name = days[0]
        for entries in days[1].values():
            for _minute, film_idx, _title in entries:
                expected_rooms[name]["films"].add(film_idx)
                expected_rooms[name]["sessions"] += 1

    server, base = serve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.clock.install(time=fixed_noon)
            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".foot-credit")

            # Footer: the credit links to the project, and both data timestamps
            # are named even when the availability snapshot is missing.
            foot = page.evaluate(
                "() => { const credit = document.querySelector('.foot-credit');"
                " const link = credit?.querySelector('a');"
                " return {text: credit?.textContent.trim() || '',"
                "   href: link?.getAttribute('href') || '',"
                "   target: link?.getAttribute('target') || '',"
                "   rel: link?.getAttribute('rel') || '',"
                "   label: link?.getAttribute('aria-label') || '',"
                "   title: link?.getAttribute('title') || '',"
                "   linkText: link?.textContent.trim() || '',"
                "   icon: !!link?.querySelector('svg.ui-icon'),"
                "   meta: document.getElementById('foot-meta')?.textContent.trim() || ''}; }")
            check("Made by Tom" in foot["text"] and foot["href"] == usage["repo_url"],
                  f"footer: Made by Tom links to the GitHub project ({foot['text']!r})")
            check(foot["icon"] and foot["linkText"] == ""
                  and "GitHub" in foot["label"] and usage["repo"] in foot["label"],
                  f"footer: GitHub link is an icon with an accessible name ({foot})")
            check(foot["target"] == "_blank"
                  and "noopener" in foot["rel"] and "noreferrer" in foot["rel"],
                  "footer: external credit link is safely opened")
            check(foot["title"] == "",
                  f"footer: GitHub symbol has no hover title text ({foot['title']!r})")
            nav = page.evaluate(
                "() => [...document.querySelectorAll('#page-nav a')].map(a => {"
                "  const icon = a.querySelector('svg.ui-icon');"
                "  const label = a.querySelector('.sr-only');"
                "  const box = icon?.getBoundingClientRect();"
                "  const r = a.getBoundingClientRect();"
                "  const lbox = label?.getBoundingClientRect();"
                "  const visible = [...a.querySelectorAll('span')]"
                "    .filter(s => !s.classList.contains('sr-only'))"
                "    .map(s => s.textContent.trim()).join(' ');"
                "  return {label: a.getAttribute('aria-label') || '',"
                "    name: a.getAttribute('aria-label') || a.textContent.trim(),"
                "    visible: visible, srOnly: !!label,"
                "    title: a.getAttribute('title') || '',"
                "    after: getComputedStyle(a, '::after').content,"
                "    iconVisible: !!(box && box.width > 8 && box.height > 8),"
                "    labelVisible: !!(lbox && lbox.width > 2),"
                "    width: r.width, height: r.height}; })")
            check(len(nav) == 7
                  and [n["name"] for n in nav] ==
                      ["Films", "Cinemas", "Offbeat", "Retro", "IMAX", "Trending", "Stats"]
                  and [n["visible"] for n in nav] ==
                      ["Films", "Cinemas", "Offbeat", "Retro", "IMAX", "", ""]
                  and all(n["title"] == "" and n["iconVisible"]
                          and not n["labelVisible"] and n["height"] >= 44
                          and n["after"] in ("none", "normal", '""') for n in nav)
                  and all(n["srOnly"] and n["label"] and n["width"] >= 44
                          for n in nav[5:]),
                  f"nav: named sections show labels, Trending/Stats stay symbols ({nav})")
            chips = page.evaluate(
                "() => [...document.querySelectorAll('#filters .chip')].map(c => ({"
                "  text: c.innerText.trim(), label: c.getAttribute('aria-label') || '',"
                "  title: c.getAttribute('title') || '',"
                "  icon: !!c.querySelector('svg.ui-icon')}))")
            check([c["text"] for c in chips] == ["", "IMAX", "In time"],
                  f"filters: mobile chips use the short travel label ({chips})")
            check(chips[0]["label"] == "Accessible screenings"
                  and chips[0]["title"] == ""
                  and all(c["icon"] for c in chips),
                  f"filters: chips carry decorative icons and accessible names without tooltip text ({chips})")
            check("sessions updated" in foot["meta"],
                  f"footer: session update time is named ({foot['meta']!r})")
            check("availability updated" in foot["meta"]
                  or "no availability snapshot" in foot["meta"],
                  f"footer: availability freshness is named ({foot['meta']!r})")

            # Stats: freshness panel and repo usage section.
            page.goto(base + "#/stats", wait_until="networkidle")
            page.wait_for_selector(".usage-panel")
            stats = page.evaluate(
                "() => { const main = document.getElementById('main');"
                " const usageEl = main.querySelector('.usage-panel');"
                " return {fresh: [...main.querySelectorAll('.freshness-bar .fresh-item')]"
                "   .map(i => ({label: i.querySelector('dt')?.textContent.trim() || '',"
                "     value: i.querySelector('dd')?.textContent.trim() || '',"
                "     when: i.querySelector('time')?.getAttribute('datetime') || ''})),"
                "  metrics: [...usageEl.querySelectorAll('.usage-metric')].map(m => ({"
                "    label: m.querySelector('.usage-label')?.textContent.trim() || '',"
                "    value: m.querySelector('.usage-value')?.textContent.trim() || '',"
                "    note: m.querySelector('.usage-note')?.textContent.trim() || ''})),"
                "  repo: {href: usageEl.querySelector('.usage-repo')?.getAttribute('href') || '',"
                "    target: usageEl.querySelector('.usage-repo')?.getAttribute('target') || '',"
                "    label: usageEl.querySelector('.usage-repo')?.getAttribute('aria-label') || '',"
                "    text: usageEl.querySelector('.usage-repo')?.textContent.trim() || '',"
                "    icon: !!usageEl.querySelector('.usage-repo svg.ui-icon')},"
                "  freshIcon: !!main.querySelector('.fresh-title svg.ui-icon'),"
                "  statIcons: main.querySelectorAll('.stat-card .stat-label svg.ui-icon').length,"
                "  sectionIcons: main.querySelectorAll('.stats-section h2 svg.ui-icon').length,"
                "  metricIcons: usageEl.querySelectorAll('.usage-label svg.ui-icon').length,"
                "  subnav: [...main.querySelectorAll('.subnav a')].map(a => ({"
                "    label: a.getAttribute('aria-label') || '',"
                "    title: a.getAttribute('title') || '',"
                "    text: a.textContent.trim(),"
                "    icon: !!a.querySelector('svg.ui-icon')})),"
                "  stamp: usageEl.querySelector('.usage-stamp time')?.getAttribute('datetime') || '',"
                "  scroll: document.documentElement.scrollWidth"
                "    <= document.documentElement.clientWidth + 1}; }")
            check([f["label"] for f in stats["fresh"]]
                  == ["Session data", "Availability data"],
                  f"stats: freshness names both data sources ({stats['fresh']})")
            check(stats["fresh"][0]["when"] == bundle["generated"],
                  f"stats: session update matches the bundle ({stats['fresh'][0]['when']})")
            avail = bundle.get("availability") or {}
            if avail.get("generated_at"):
                check(stats["fresh"][1]["when"] == avail["generated_at"],
                      "stats: availability update matches the bundle")
            else:
                check(stats["fresh"][1]["value"] == "Not included in this build",
                      f"stats: missing availability is explicit ({stats['fresh'][1]['value']!r})")
            expected_labels = ["Repository views", "Repository clones", "Stars",
                               "Commits \u00b7 30 days"]
            check([m["label"] for m in stats["metrics"]] == expected_labels,
                  f"stats: usage metrics are labelled ({[m['label'] for m in stats['metrics']]})")
            expected_values = [
                f"{usage['traffic']['views']['count']:,}",
                f"{usage['traffic']['clones']['count']:,}",
                f"{usage['repo_stats']['stars']:,}",
                f"{usage['repo_stats']['commits_30d']:,}",
            ]
            check([m["value"] for m in stats["metrics"]] == expected_values,
                  f"stats: usage metric values match the snapshot ({expected_values})")
            check("unique viewers" in stats["metrics"][0]["note"]
                  and "unique cloners" in stats["metrics"][1]["note"]
                  and "active day" in stats["metrics"][3]["note"],
                  "stats: usage metrics explain unique counts and commit activity")
            check(stats["repo"]["href"] == usage["repo_url"]
                  and stats["repo"]["target"] == "_blank",
                  "stats: usage panel links to the repository")
            check(stats["repo"]["icon"] and stats["repo"]["text"] == ""
                  and "GitHub" in stats["repo"]["label"],
                  f"stats: repo link is an icon with an accessible name ({stats['repo']})")
            check(stats["freshIcon"] and stats["statIcons"] == 4
                  and stats["sectionIcons"] == 3 and stats["metricIcons"] == 4,
                  f"stats: card, section and metric icons are present ({stats})")
            check([a["label"] for a in stats["subnav"]]
                  == ["7 days", "30 days", "All upcoming"]
                  and all(a["icon"] and a["text"] == "" and a["title"] == ""
                          for a in stats["subnav"]),
                  f"stats: window tabs show only symbols with accessible names ({stats['subnav']})")
            check(stats["stamp"] == usage["fetched_at"],
                  f"stats: usage snapshot time matches ({stats['stamp']})")
            check(stats["scroll"], "stats: freshness and usage fit 390px")

            # Trending: rank, subnav and card symbols are restored.
            page.goto(base + "#/trending", wait_until="networkidle")
            page.wait_for_selector(".trend-card")
            trend = page.evaluate(
                "() => { const main = document.getElementById('main');"
                " return {cards: main.querySelectorAll('.trend-card').length,"
                "   ranks: [...main.querySelectorAll('.trend-rank')].map(r => ({"
                "     text: r.textContent.trim(), icon: !!r.querySelector('svg.ui-icon')})),"
                "   subnav: [...main.querySelectorAll('.subnav a')].map(a => ({"
                "     label: a.getAttribute('aria-label') || '',"
                "     title: a.getAttribute('title') || '',"
                "     text: a.textContent.trim(),"
                "     icon: !!a.querySelector('svg.ui-icon')}))}; }")
            check(trend["cards"] > 0 and len(trend["ranks"]) == trend["cards"]
                  and all(r["icon"] and r["text"][0] == "#" for r in trend["ranks"]),
                  f"trending: every rank carries a symbol ({trend['ranks'][:3]})")
            check([a["label"] for a in trend["subnav"]]
                  == ["Trending", "New this week", "All upcoming"]
                  and all(a["icon"] and a["text"] == "" and a["title"] == ""
                          for a in trend["subnav"]),
                  f"trending: view tabs show only symbols with accessible names ({trend['subnav']})")

            # Offbeat: film-first. A small strip previews every independent
            # room once, then one poster card per film on in the next seven
            # days, each with its next session captured from the bundle.
            page.goto(base + "#/offbeat", wait_until="networkidle")
            page.wait_for_selector(".offbeat-film")
            off = page.evaluate(
                "() => { const main = document.getElementById('main');"
                " return {title: document.title, h1: main.querySelector('h1')?.textContent.trim(),"
                "   pine: getComputedStyle(document.documentElement)"
                "     .getPropertyValue('--pine').trim(),"
                "   sections: [...main.querySelectorAll('.offbeat-sec-head h2,"
                "     .offbeat-rooms-head h2')].map(h => h.textContent.trim()),"
                "   legacy: main.querySelectorAll("
                "     '.offbeat-card, .offbeat-old, .offbeat-olds, .offbeat-week,"
                "      .offbeat-grid, .offbeat-mini, .offbeat-blurb').length,"
                "   rooms: [...main.querySelectorAll('.offbeat-room')].map(a => ({"
                "     href: a.getAttribute('href') || '',"
                "     label: a.getAttribute('aria-label') || '',"
                "     short: a.querySelector('.offbeat-room-name')?.textContent.trim() || '',"
                "     meta: a.querySelector('.offbeat-room-meta')?.textContent.trim() || '',"
                "     tone: [...a.classList].find(x => x.startsWith('cine-')) || '',"
                "     toneValue: getComputedStyle(a).getPropertyValue('--cine').trim(),"
                "     height: a.getBoundingClientRect().height})),"
                "   films: [...main.querySelectorAll('.offbeat-film')].map(a => ({"
                "     href: a.getAttribute('href') || '',"
                "     label: a.getAttribute('aria-label') || '',"
                "     title: a.querySelector('.tile-title')?.textContent.trim() || '',"
                "     meta: a.querySelector('.tile-meta')?.textContent.trim() || '',"
                "     poster: !!a.querySelector('.tile-poster'),"
                "     scores: a.querySelector('.tile-scores')?.textContent.trim() || ''})),"
                "   scroll: document.documentElement.scrollWidth"
                "     <= document.documentElement.clientWidth + 1}; }")
            check(off["title"] == "Offbeat \u2014 cinemelb" and off["h1"] == "Offbeat",
                  f"offbeat: exact title and h1 ({off['title']!r}, {off['h1']!r})")
            check(off["pine"] == "" and off["legacy"] == 0,
                  f"offbeat: old cards, old-soul list and green tokens are gone "
                  f"({off['pine']!r}, {off['legacy']})")
            check(off["sections"] == ["Independent cinemas", "On the screens this week"],
                  f"offbeat: room strip and film grid headings ({off['sections']})")
            room_hrefs = {unquote(r["href"]) for r in off["rooms"]}
            check(len(off["rooms"]) == len(independent)
                  and room_hrefs == {f"#/cinema/{name}" for name in independent},
                  f"offbeat: every independent venue is previewed once "
                  f"({len(off['rooms'])}/{len(independent)})")
            room_meta_ok = True
            for r in off["rooms"]:
                name = unquote(r["href"])[len("#/cinema/"):]
                exp = expected_rooms.get(name, {"films": set(), "sessions": 0})
                n_f, n_s = len(exp["films"]), exp["sessions"]
                want = (f"{n_f} film{'s' if n_f != 1 else ''} \u00b7 "
                        f"{n_s} session{'s' if n_s != 1 else ''}") if n_s \
                    else "Nothing in the next 7 days"
                if r["meta"] != want or r["label"] != f"{name} \u2014 {want}":
                    room_meta_ok = False
                if n_s and r["short"] == name:
                    room_meta_ok = False
            check(room_meta_ok,
                  "offbeat: room previews carry film and session counts for the next seven days")
            tones = [(r["tone"], r["toneValue"]) for r in off["rooms"]]
            check(all(t.startswith("cine-") and v for t, v in tones)
                  and all(r["height"] >= 44 for r in off["rooms"]),
                  f"offbeat: rooms keep their tone marks and tap targets ({len(tones)})")
            films_by_href = {unquote(f["href"]): f for f in off["films"]}
            check(len(off["films"]) == len(expected_offbeat) == len(films_by_href)
                  and set(films_by_href) ==
                      {f"#/film/{e['key']}" for e in expected_offbeat.values()},
                  f"offbeat: every film on at the independents appears once "
                  f"({len(off['films'])}/{len(expected_offbeat)})")
            offbeat_meta_ok = True
            for entry in expected_offbeat.values():
                card = films_by_href.get(f"#/film/{entry['key']}")
                if not card or not card["poster"]:
                    offbeat_meta_ok = False
                    continue
                if card["label"] != expected_label(entry):
                    offbeat_meta_ok = False
                next_date, next_minute, _, _ = entry["next"]
                tail = f" \u00b7 {day_label(next_date)}, {clock_label(next_minute)}"
                if not card["meta"].endswith(tail):
                    offbeat_meta_ok = False
                if isinstance(entry["year"], int) and not card["meta"].startswith(
                        f"{entry['year']} \u00b7 "):
                    offbeat_meta_ok = False
                if len(entry["cinemas"]) > 1 and f"{len(entry['cinemas'])} cinemas" not in card["meta"]:
                    offbeat_meta_ok = False
            check(offbeat_meta_ok,
                  f"offbeat: film cards name the next session for all "
                  f"{len(expected_offbeat)} films")
            check(off["scroll"], "offbeat: page fits 390px")
            page.set_viewport_size({"width": 320, "height": 800})
            page.wait_for_timeout(60)
            check(page.evaluate(
                "() => document.documentElement.scrollWidth"
                " <= document.documentElement.clientWidth + 1"),
                "offbeat: page fits 320px")
            page.set_viewport_size({"width": 390, "height": 844})

            # Retro: every upcoming retro film in every cinema, ordered by its
            # next session, with the same poster-card treatment.
            page.goto(base + "#/retro", wait_until="networkidle")
            page.wait_for_selector(".retro-film")
            retro = page.evaluate(
                "() => { const main = document.getElementById('main');"
                " return {title: document.title, h1: main.querySelector('h1')?.textContent.trim(),"
                "   navCurrent: document.querySelector('#page-nav [aria-current=\"page\"]')"
                "     ?.textContent.trim() || '',"
                "   heading: main.querySelector('.offbeat-sec-head h2')?.textContent.trim() || '',"
                "   rooms: main.querySelectorAll('.offbeat-room').length,"
                "   films: [...main.querySelectorAll('.retro-film')].map(a => ({"
                "     href: a.getAttribute('href') || '',"
                "     label: a.getAttribute('aria-label') || '',"
                "     title: a.querySelector('.tile-title')?.textContent.trim() || '',"
                "     meta: a.querySelector('.tile-meta')?.textContent.trim() || '',"
                "     poster: !!a.querySelector('.tile-poster')})),"
                "   scroll: document.documentElement.scrollWidth"
                "     <= document.documentElement.clientWidth + 1}; }")
            check(retro["title"] == "Retro \u2014 cinemelb" and retro["h1"] == "Retro"
                  and retro["navCurrent"] == "Retro",
                  f"retro: exact title, h1 and active nav ({retro['title']!r}, {retro['h1']!r})")
            check(retro["heading"] == "Classics on the big screen" and retro["rooms"] == 0,
                  f"retro: film grid heading without the room strip ({retro['heading']!r})")
            retro_by_href = {unquote(f["href"]): f for f in retro["films"]}
            check(len(retro["films"]) == len(expected_retro) == len(retro_by_href)
                  and set(retro_by_href) ==
                      {f"#/film/{e['key']}" for e in expected_retro.values()},
                  f"retro: every upcoming retro film appears once "
                  f"({len(retro['films'])}/{len(expected_retro)})")
            retro_ok = True
            previous = None
            for card in retro["films"]:
                entry = next((e for e in expected_retro.values()
                              if f"#/film/{e['key']}" == unquote(card["href"])), None)
                if not entry or not card["poster"] or card["label"] != expected_label(entry):
                    retro_ok = False
                    continue
                next_date, next_minute, _, _ = entry["next"]
                stamp = (next_date, next_minute)
                if previous is not None and stamp < previous:
                    retro_ok = False
                previous = stamp
                tail = f" \u00b7 {day_label(next_date)}, {clock_label(next_minute)}"
                if not card["meta"].endswith(tail):
                    retro_ok = False
                if len(entry["cinemas"]) > 1 and f"{len(entry['cinemas'])} cinemas" not in card["meta"]:
                    retro_ok = False
            check(retro_ok,
                  f"retro: cards match the bundle and lead with the next session "
                  f"({len(expected_retro)} films)")
            check(retro["scroll"], "retro: page fits 390px")
            page.set_viewport_size({"width": 320, "height": 800})
            page.wait_for_timeout(60)
            check(page.evaluate(
                "() => document.documentElement.scrollWidth"
                " <= document.documentElement.clientWidth + 1"),
                "retro: page fits 320px")
            page.set_viewport_size({"width": 390, "height": 844})

            # A bundle without a usage snapshot degrades to the stats page
            # without the repository section, not an error.
            bare = dict(bundle)
            bare.pop("usage", None)
            bare_page = browser.new_page(viewport={"width": 390, "height": 844})
            bare_page.route(
                "**/data/bundle.json",
                lambda route: route.fulfill(
                    status=200, content_type="application/json",
                    body=json.dumps(bare)))
            bare_page.goto(base + "#/stats", wait_until="networkidle")
            bare_page.wait_for_selector(".freshness-bar")
            state = bare_page.evaluate(
                "() => ({usage: !!document.querySelector('.usage-panel'),"
                " fresh: !!document.querySelector('.freshness-bar'),"
                " h1: document.querySelector('#main h1')?.textContent.trim() || ''})")
            check(state["h1"] == "Melbourne cinema stats" and state["fresh"]
                  and not state["usage"],
                  f"stats: absent usage snapshot omits the usage panel ({state})")
            bare_page.close()
            browser.close()
    finally:
        server.shutdown()

    return report()


if __name__ == "__main__":
    sys.exit(main())
