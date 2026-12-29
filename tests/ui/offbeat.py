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
            check(len(nav) == 6
                  and [n["name"] for n in nav] ==
                      ["Today", "Cinemas", "Offbeat", "IMAX", "Trending", "Stats"]
                  and [n["visible"] for n in nav] ==
                      ["Today", "Cinemas", "Offbeat", "IMAX", "", ""]
                  and all(n["title"] == "" and n["iconVisible"]
                          and not n["labelVisible"] and n["height"] >= 44
                          and n["after"] in ("none", "normal", '""') for n in nav)
                  and all(n["srOnly"] and n["label"] and n["width"] >= 44
                          for n in nav[4:]),
                  f"nav: named sections show labels, Trending/Stats stay symbols ({nav})")
            chips = page.evaluate(
                "() => [...document.querySelectorAll('#filters .chip')].map(c => ({"
                "  text: c.textContent.trim(), label: c.getAttribute('aria-label') || '',"
                "  title: c.getAttribute('title') || '',"
                "  icon: !!c.querySelector('svg.ui-icon')}))")
            check([c["text"] for c in chips] == ["", "IMAX", "Leaves time to get there"],
                  f"filters: Accessible screenings shows only the wheelchair symbol ({chips})")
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

            # Offbeat: every independent venue appears once, each card has its
            # own theme and a seven-day programme captured from the bundle.
            page.goto(base + "#/offbeat", wait_until="networkidle")
            page.wait_for_selector(".offbeat-card")
            off = page.evaluate(
                "() => { const main = document.getElementById('main');"
                " return {title: document.title, h1: main.querySelector('h1')?.textContent.trim(),"
                "   pine: getComputedStyle(document.documentElement)"
                "     .getPropertyValue('--pine').trim(),"
                "   legacy: main.querySelectorAll("
                "     '.offbeat-mini, .offbeat-blurb, .offbeat-line').length,"
                "   cards: [...main.querySelectorAll('.offbeat-card')].map(c => ({"
                "     name: c.querySelector('.offbeat-name')?.textContent.trim() || '',"
                "     href: c.querySelector('.offbeat-name a')?.getAttribute('href') || '',"
                "     go: c.querySelector('.offbeat-go')?.getAttribute('href') || '',"
                "     tone: [...c.classList].find(x => x.startsWith('cine-')) || '',"
                "     toneValue: getComputedStyle(c).getPropertyValue('--cine').trim(),"
                "     empty: c.querySelector('.offbeat-empty')?.textContent.trim() || '',"
                "     days: [...c.querySelectorAll('.offbeat-day')].map(d => ({"
                "       date: d.getAttribute('data-date') || '',"
                "       label: d.querySelector('.offbeat-day-label')?.textContent.trim() || '',"
                "       films: [...d.querySelectorAll('.offbeat-film')]"
                "         .map(f => f.textContent.trim()),"
                "       times: [...d.querySelectorAll('.offbeat-time')]"
                "         .map(f => f.textContent.trim()),"
                "       sessionHrefs: [...d.querySelectorAll('.offbeat-session')]"
                "         .map(a => a.getAttribute('href') || ''),"
                "       more: d.querySelector('.offbeat-more')?.textContent.trim() || '',"
                "       moreHref: d.querySelector('.offbeat-more')?.getAttribute('href') || ''"
                "     }))})),"
                "   olds: [...main.querySelectorAll('.offbeat-old')].map(o => ({"
                "     year: o.querySelector('.offbeat-old-year')?.textContent.trim() || '',"
                "     title: o.querySelector('.offbeat-old-title')?.textContent.trim() || '',"
                "     href: o.querySelector('.offbeat-old-title')?.getAttribute('href') || ''})),"
                "   scroll: document.documentElement.scrollWidth"
                "     <= document.documentElement.clientWidth + 1}; }")
            check(off["title"] == "Offbeat \u2014 cinemelb" and off["h1"] == "Offbeat",
                  f"offbeat: exact title and h1 ({off['title']!r}, {off['h1']!r})")
            check(off["pine"] == "" and off["legacy"] == 0,
                  f"offbeat: green tokens, blurbs, quotes and minis are gone ({off['pine']!r}, {off['legacy']})")
            names = [c["name"] for c in off["cards"]]
            check(len(names) == len(set(names)) and set(names) == independent,
                  f"offbeat: every independent venue appears once ({len(names)}/{len(independent)})")
            check(all(c["href"] == c["go"] and c["href"].startswith("#/cinema/")
                      for c in off["cards"]),
                  "offbeat: each themed card links to its venue page")
            tones = [(c["tone"], c["toneValue"]) for c in off["cards"]]
            check(all(t.startswith("cine-") and v for t, v in tones)
                  and len({v for _, v in tones}) == len(tones),
                  f"offbeat: each card carries its own cinema tone ({len(set(tones))}/{len(tones)})")
            programme_ok = True
            day_checks = 0
            for card in off["cards"]:
                expected = expected_week.get(card["name"], {})
                shown_dates = [d["date"] for d in card["days"]]
                if shown_dates != sorted(expected):
                    programme_ok = False
                    break
                if not expected and not card["empty"]:
                    programme_ok = False
                    break
                for day in card["days"]:
                    entries = expected[day["date"]]
                    if day["label"] != ("Today" if day["date"] == today else
                                        "Tomorrow" if day["date"] == bundle["dates"][today_idx + 1]
                                        else day["label"]):
                        programme_ok = False
                    if day["films"] != [e[2] for e in entries[:2]]:
                        programme_ok = False
                    if len(day["times"]) != len(day["films"]) or not all(
                            any(t.endswith(s) for s in ("am", "pm")) for t in day["times"]):
                        programme_ok = False
                    if len(day["sessionHrefs"]) != len(day["films"]) or not all(
                            h.startswith("#/film/") for h in day["sessionHrefs"]):
                        programme_ok = False
                    extra = max(0, len(entries) - 2)
                    if extra and (day["more"] != f"+{extra} more"
                                  or unquote(day["moreHref"]) !=
                                  f"#/cinema/{card['name']}/{day['date']}"):
                        programme_ok = False
                    if not extra and day["more"]:
                        programme_ok = False
                    day_checks += 1
            check(programme_ok and day_checks > 0,
                  f"offbeat: seven-day programmes match the bundle ({day_checks} venue-days)")
            check(len(off["olds"]) <= 6 and all(
                ((o["year"] == "Retro" or 1900 < int(o["year"]) <= 2005))
                and o["title"] and o["href"].startswith("#/film/")
                for o in off["olds"]),
                f"offbeat: old-soul picks are pre-2006 or retrospective films ({len(off['olds'])})")
            check(off["scroll"], "offbeat: page fits 390px")
            page.set_viewport_size({"width": 320, "height": 800})
            page.wait_for_timeout(60)
            check(page.evaluate(
                "() => document.documentElement.scrollWidth"
                " <= document.documentElement.clientWidth + 1"),
                "offbeat: page fits 320px")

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
