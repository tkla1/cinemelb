/* cinemelb — static single-page app.
 *
 * The whole dataset is one JSON bundle fetched once. Every query the CLI
 * answers is answered here in memory: "what's on today", "what's still
 * catchable", "all times for this film".
 *
 * The bundle is index-table shaped: a screening row is nine integers into
 * shared tables. Routing is hash-based, so the app never asks the server for a
 * path — a Pages SPA fallback answers unknown paths with the shell and a 200,
 * which would turn a mistyped data URL into a silently parsed HTML document.
 * Each source edit changes the content-hashed asset URL in dist/index.html.
 */
'use strict';

(function () {
  // ------------------------------------------------------------------ config
  var LEAD_MINUTES = 20;      // a session starting sooner than this is not catchable
  var SOON_WINDOW = 120;      // "Starting soon" covers the next two hours
  var SOON_LIMIT = 5;         // five is a decision screen, not another list
  var RAIL_DAYS = 14;         // days shown in the day rail
  var TZ = 'Australia/Melbourne';
  // Planning speeds for travel estimates. Car matches cinemelb.geo.SPEED_KMH.drive
  // and public transport matches .transit, so the page and the CLI quote the same
  // figure for the same venue. Transit also carries a wait/egress allowance:
  // a tram is slower than a car and you stand at the stop before you move.
  var DRIVE_KMH = 22;
  var TRANSIT_KMH = 18;
  var TRANSIT_WAIT = 5;

  // Sessions starting before this many minutes past midnight belong to the
  // previous listing day (a 00:31 session is Friday's late night). Cinemas run
  // nothing else that early, so 06:00 is a safe cutoff.
  var LATE_CUTOFF = 6 * 60;

  // Session filters. "after" is a minute past midnight, so one preset works on
  // every day; "within" is a drive-time ceiling in minutes and only appears
  // once a place is set. Both are session-level, so they behave identically in
  // the day list and on a film page.
  var AFTER_PRESETS = [
    [0, 'Any time'],
    [12 * 60, 'After 12pm'],
    [15 * 60, 'After 3pm'],
    [17 * 60, 'After 5pm'],
    [18 * 60, 'After 6pm'],
    [19 * 60, 'After 7pm'],
    [20 * 60, 'After 8pm'],
    [21 * 60, 'After 9pm']
  ];
  var WITHIN_PRESETS = [
    [0, 'Any distance'],
    [10, 'Within 10 min'],
    [20, 'Within 20 min'],
    [30, 'Within 30 min'],
    [45, 'Within 45 min'],
    [60, 'Within 60 min']
  ];
  // Time-of-day buckets for the "by time" grouping. A day holds ~1,900
  // sessions, so a flat timeline is unreadable; buckets keep the pivot useful.
  // Late night runs past midnight: shifted rows carry minute + 1440.
  var TIME_BUCKETS = [
    { from: 0, to: 12 * 60, name: 'Morning', slug: 'morning' },
    { from: 12 * 60, to: 17 * 60, name: 'Afternoon', slug: 'afternoon' },
    { from: 17 * 60, to: 21 * 60, name: 'Evening', slug: 'evening' },
    { from: 21 * 60, to: 30 * 60, name: 'Late night', slug: 'late-night' }
  ];
  // Ordering of the day's film cards. "Soonest" is the schedule reading;
  // "Top rated" is the one that needs scores, so those are a first-class part
  // of the card rather than something hidden in the expanded body. The two
  // travel modes order by leave-by time and only exist once a place is set.
  var SORTS = [
    ['soonest', 'Soonest'],
    ['car', 'Soonest by car'],
    ['pt', 'Soonest by PT'],
    ['rating', 'Top rated'],
    ['title', 'Title A–Z'],
    ['near', 'Nearest']
  ];
  // The film page orders venues for one film, so rating/title do not apply;
  // its four modes mirror the day's schedule/travel choices.
  var FILM_SORTS = [
    ['soonest', 'Soonest'],
    ['car', 'Soonest by car'],
    ['pt', 'Soonest by PT'],
    ['near', 'Nearest']
  ];
  // Search results are ranked by match first; the other two are deliberate
  // re-orderings of the full result set.
  var SEARCH_SORTS = [
    ['relevance', 'Best match'],
    ['rating', 'Top rated'],
    ['title', 'Title A–Z']
  ];

  // ------------------------------------------------------------------- state
  var S = {
    bundle: null,
    cinemas: [],
    films: [],
    rowFilm: null, rowCinema: null, rowMinute: null,
    rowDate: null, rowFormat: null, rowAttr: null,
    rowUrl: null, rowScreen: null, rowSold: null,
    byDate: null,
    byFilm: null,
    today: 0,          // index into bundle.dates
    nowMinute: 0,
    filters: { accessible: false, imax: false, kind: '', chain: '', genre: '', later: false, after: 0, within: 0 },
    filtersOpen: false,  // mobile only: the selects panel behind the Filters button
    nearOpen: false,     // mobile only: the address field behind the pin button
    group: 'film',       // day view: 'film' | 'cinema' | 'time'
    filmGroup: 'day',    // film view: 'day' | 'cinema' | 'time'
    sort: 'soonest',    // day view: 'soonest' | 'car' | 'pt' | 'rating' | 'title' | 'near'
    sortSaved: false,   // has the user chosen a sort explicitly?
    filmSort: 'soonest', // film view venues: 'soonest' | 'car' | 'pt' | 'near'
    layout: 'list',    // day view: 'list' | 'grid' (grid = poster tiles)
    searchSort: 'relevance',  // search view: 'relevance' | 'rating' | 'title'
    soonOpen: null,    // Starting soon disclosure: 'open' | 'closed' | null (by width)
    cardHtml: Object.create(null),   // lazy card bodies for this render
    cardsOpen: Object.create(null),  // card keys the reader opened (survives Back)
    activeRouteKey: '',
    routeKey: '',      // last route, for moving focus only on navigation
    renderedOnce: false,
    place: null,       // { name, lat, lon, source } once a location is set
    alerts: [],        // [{ id, kind: 'director'|'genre'|'keyword', value, notify }]
    alertSeen: {},     // 'alertId|filmKey' -> true, so a match notifies once
    route: { name: 'day', date: null, film: null, q: null, view: null, window: null, cinema: null }
  };

  var ALERTS_KEY = 'cinemelb-alerts';
  var ALERT_SEEN_KEY = 'cinemelb-alert-seen';
  var ALERT_KINDS = [['director', 'Director'], ['genre', 'Genre'], ['keyword', 'Keyword']];
  var alertSeq = 0;

  var D = {};

  // ------------------------------------------------------------ time helpers
  var dtf = null;
  try {
    dtf = new Intl.DateTimeFormat('en-AU', {
      timeZone: TZ, hour12: false,
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit'
    });
  } catch (e) { dtf = null; }

  function pad(n) { return (n < 10 ? '0' : '') + n; }

  function melbourneNow() {
    var now = new Date();
    if (!dtf) {
      return { date: now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate()),
               minute: now.getHours() * 60 + now.getMinutes() };
    }
    var p = {};
    var parts = dtf.formatToParts(now);
    for (var i = 0; i < parts.length; i++) p[parts[i].type] = parts[i].value;
    return { date: p.year + '-' + p.month + '-' + p.day,
             minute: (parseInt(p.hour, 10) % 24) * 60 + parseInt(p.minute, 10) };
  }

  var DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var DOW_LONG = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var MON_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                  'August', 'September', 'October', 'November', 'December'];

  /* Parse an ISO date as a *local* midnight. `new Date("2026-11-25")` is parsed
     as UTC, which lands on the previous day in Melbourne. */
  function parseDay(iso) {
    var p = iso.split('-');
    return new Date(+p[0], +p[1] - 1, +p[2]);
  }

  function dayParts(iso) {
    var d = parseDay(iso);
    return { dow: DOW[d.getDay()], dowLong: DOW_LONG[d.getDay()],
             day: d.getDate(), mon: MON[d.getMonth()], monLong: MON_LONG[d.getMonth()] };
  }

  function shortDay(iso) {
    var p = dayParts(iso);
    return p.dow + ' ' + p.day + ' ' + p.mon;
  }

  /* Long-range coverage is quoted with its year; today's dates are not. */
  function coverDay(iso) {
    var p = dayParts(iso);
    var thisYear = parseDay(melbourneNow().date).getFullYear();
    var year = parseDay(iso).getFullYear();
    return p.dow + ' ' + p.day + ' ' + p.mon + (year === thisYear ? '' : ' ' + year);
  }

  function longDay(iso) {
    var p = dayParts(iso);
    return p.dowLong + ' ' + p.day + ' ' + p.monLong;
  }

  /* Melbourne cinemas write "7pm", "7:30pm", "12pm" — never "07:00". Minutes
     past 24:00 are late-night sessions shifted onto the previous listing day. */
  function clock(minute) {
    var m = ((minute % 1440) + 1440) % 1440;
    var h = Math.floor(m / 60), mm = m % 60;
    var suffix = h >= 12 ? 'pm' : 'am';
    var h12 = h % 12;
    if (h12 === 0) h12 = 12;
    return h12 + (mm ? ':' + pad(mm) : '') + suffix;
  }

  function relative(iso) {
    var i = S.bundle.dates.indexOf(iso);
    if (i < 0) return '';
    var delta = i - S.today;
    if (delta === 0) return 'Today';
    if (delta === 1) return 'Tomorrow';
    if (delta === -1) return 'Yesterday';
    return '';
  }

  /* A day-view time section carries its range into the film page as a route
     slug, so opening a film from "Late night" lists that film's late-night
     sessions first. Unknown slugs are ignored rather than treated as a
     filter, which keeps an old link working after the buckets change. */
  function bucketBySlug(slug) {
    if (!slug) return null;
    for (var i = 0; i < TIME_BUCKETS.length; i++) {
      if (TIME_BUCKETS[i].slug === slug) return TIME_BUCKETS[i];
    }
    return null;
  }

  function inBucket(row, bucket) {
    var m = S.rowMinute[row];
    return m >= bucket.from && m < bucket.to;
  }

  // -------------------------------------------------------------- location
  /* A location is one of: a bundle gazetteer hit, a Nominatim lookup, the
     browser's own coordinates, or a literal "lat,lon". Distances are
     great-circle, and drive time divides by DRIVE_KMH — the same estimate the
     CLI prints, so "near Brunswick" reads the same in both places. */

  function haversineKm(lat1, lon1, lat2, lon2) {
    var R = 6371.0088;
    var p1 = lat1 * Math.PI / 180, p2 = lat2 * Math.PI / 180;
    var dphi = (lat2 - lat1) * Math.PI / 180;
    var dlam = (lon2 - lon1) * Math.PI / 180;
    var a = Math.sin(dphi / 2) * Math.sin(dphi / 2) +
            Math.cos(p1) * Math.cos(p2) * Math.sin(dlam / 2) * Math.sin(dlam / 2);
    return 2 * R * Math.asin(Math.sqrt(a));
  }

  function kmTo(cinemaIdx) {
    if (!S.place) return null;
    var c = S.cinemas[cinemaIdx];
    if (!c || c[6] == null || c[7] == null) return null;
    return haversineKm(S.place.lat, S.place.lon, c[6], c[7]);
  }

  /* Nearest row venue and its distance; the index is the Maps destination. */
  function nearestOf(rows) {
    var best = null;
    for (var i = 0; i < rows.length; i++) {
      var idx = S.rowCinema[rows[i]];
      var km = kmTo(idx);
      if (km != null && (best === null || km < best.km)) best = { km: km, idx: idx };
    }
    return best;
  }

  function fmtKm(km) {
    if (km == null) return '';
    if (km < 1) return Math.max(10, Math.round(km * 100) * 10) + ' m';
    if (km < 10) return km.toFixed(1) + ' km';
    return Math.round(km) + ' km';
  }

  /* Both estimates are planning figures, not schedules: distance over a flat
     speed, rounded up to a whole minute. PT adds the wait/egress allowance so a
     short hop does not read as "1 min". */
  function driveMinutes(km) {
    return Math.max(1, Math.round(km / DRIVE_KMH * 60));
  }

  function transitMinutes(km) {
    return Math.max(1, Math.round(km / TRANSIT_KMH * 60) + TRANSIT_WAIT);
  }

  /* A travel bit is a nowrap unit: icon, figure, mode word, car first then PT.
     Each estimate links to Maps directions in its own mode; origin is left to
     Maps, so the typed place never rides in the URL. */
  function travelBit(mode, km, cinemaIdx) {
    if (km == null) return '';
    var c = S.cinemas[cinemaIdx] || [];
    var min = mode === 'pt' ? transitMinutes(km) : driveMinutes(km);
    var modeName = mode === 'pt' ? 'transit' : 'driving';
    var words = '~' + min + ' min ' + (mode === 'pt' ? 'PT' : 'drive');
    var cls = 'travel travel-' + mode;
    var inner = travelIcon(mode) + '<span class="travel-t">' + words + '</span>';
    // An estimate exists only with coordinates (kmTo needs them).
    if (c[6] == null || c[7] == null) {
      return '<span class="' + cls + '">' + inner + '</span>';
    }
    var url = 'https://www.google.com/maps/dir/?api=1&destination=' + c[6] + ',' +
      c[7] + '&travelmode=' + modeName;
    return '<a class="' + cls + '" href="' + esc(safeHref(url)) + '" target="_blank"' +
      ' rel="noopener noreferrer" aria-label="' + esc(words + ' \u2014 ' + modeName +
      ' directions to ' + c[0] + ' (opens Google Maps)') + '">' + inner + '</a>';
  }

  function travelBits(km, cinemaIdx) {
    if (km == null) return '';
    // The space is the line-break opportunity: the two units stay whole, but
    // on a narrow card the PT figure may drop under the car figure, and each
    // unit is its own tap target with its own mode.
    return travelBit('car', km, cinemaIdx) + ' ' + travelBit('pt', km, cinemaIdx);
  }

  function titleCase(text) {
    var acronyms = { cbd: 'CBD', qv: 'QV', au: 'AU', vic: 'VIC', unsw: 'UNSW' };
    return text.split(' ').map(function (word) {
      if (!word) return word;
      var lower = word.toLowerCase();
      if (acronyms[lower]) return acronyms[lower];
      return lower.charAt(0).toUpperCase() + lower.slice(1);
    }).join(' ');
  }

  function bundlePlace(q) {
    var places = S.bundle.places || [];
    var key = q.toLowerCase().replace(/[.,]/g, ' ').replace(/\s+/g, ' ').trim();
    if (key.length < 3) return null;
    var best = null, bestScore = -1;
    for (var i = 0; i < places.length; i++) {
      var name = places[i][0];
      var score = -1;
      if (name === key) score = 100;
      else if (name.indexOf(key) === 0) score = 80;
      else if (name.indexOf(' ' + key) > 0) score = 70;
      else if (key.length >= 4 && name.indexOf(key) > 0) score = 50;
      if (score > bestScore) { bestScore = score; best = places[i]; }
    }
    if (!best) return null;
    return { name: titleCase(best[0]), lat: best[1], lon: best[2], source: 'gazetteer' };
  }

  function parseLatLon(q) {
    var m = /^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$/.exec(q);
    if (!m) return null;
    var lat = parseFloat(m[1]), lon = parseFloat(m[2]);
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
    return { name: lat.toFixed(4) + ', ' + lon.toFixed(4), lat: lat, lon: lon, source: 'coords' };
  }

  function shortLabel(displayName) {
    // Nominatim returns "91, Swan Street, Cremorne, Yarra, Victoria, 3121,
    // Australia" or "Fitzroy North, Yarra, Victoria, Australia". Keep the
    // street (folding a leading house number into it) and the suburb, drop the
    // administrative tail.
    var parts = String(displayName || '').split(',').map(function (s) { return s.trim(); });
    var skip = /^(australia|victoria|new south wales|vic|nsw|\d{4})$/i;
    var keep = [];
    for (var i = 0; i < parts.length && keep.length < 2; i++) {
      var part = parts[i];
      if (!part || skip.test(part)) continue;
      if (/^\d+[a-z]?$/i.test(part) && parts[i + 1]) {
        keep.push(part + ' ' + parts[++i]);
        continue;
      }
      keep.push(part);
    }
    return keep.join(', ') || 'that address';
  }

  function geocodeRemote(q) {
    var cache;
    try { cache = JSON.parse(localStorage.getItem('cinemelb-geocache') || '{}'); }
    catch (e) { cache = {}; }
    if (cache[q]) return Promise.resolve(cache[q]);

    var url = 'https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1'
            + '&countrycodes=au&q=' + encodeURIComponent(q);
    return fetch(url, { headers: { Accept: 'application/json' } })
      .then(function (resp) {
        if (!resp.ok) throw new Error('lookup returned HTTP ' + resp.status);
        return resp.json();
      })
      .then(function (list) {
        if (!list || !list.length) throw new Error('no match for that address');
        var hit = {
          name: shortLabel(list[0].display_name),
          lat: parseFloat(list[0].lat),
          lon: parseFloat(list[0].lon),
          source: 'nominatim'
        };
        try {
          if (Object.keys(cache).length > 40) cache = {};
          cache[q] = hit;
          localStorage.setItem('cinemelb-geocache', JSON.stringify(cache));
        } catch (e) { /* private mode */ }
        return hit;
      });
  }

  function nearestCinemaOverall() {
    var best = null;
    for (var i = 0; i < S.cinemas.length; i++) {
      var km = kmTo(i);
      if (km != null && (best === null || km < best.km)) {
        best = { km: km, idx: i };
      }
    }
    return best;
  }

  function setNearStatus(html, cls) {
    var el = document.getElementById('near-status');
    if (!el) return;
    el.className = 'near-status' + (cls ? ' ' + cls : '');
    el.innerHTML = html;
  }

  /* Focus the address input, revealing the mobile address field if it is
     folded into its toggle button. */
  function focusNearInput() {
    var input = document.getElementById('near-q');
    if (!input) return;
    if (!input.getClientRects().length) {
      S.nearOpen = true;
      syncControls();
    }
    try { input.focus({ preventScroll: true }); } catch (e) { input.focus(); }
  }

  function renderNear() {
    var btn = document.getElementById('near-me');
    if (!btn) return;
    if (!S.place) {
      btn.classList.remove('is-on');
      btn.setAttribute('aria-pressed', 'false');
      setNearStatus('');
      return;
    }
    btn.classList.add('is-on');
    btn.setAttribute('aria-pressed', 'true');
    var near = S.bundle ? nearestCinemaOverall() : null;
    var bits = ['Near <strong>' + esc(S.place.name) + '</strong>'];
    if (near) {
      bits.push('nearest cinema ' + fmtKm(near.km) + ' ' + travelBits(near.km, near.idx));
    }
    setNearStatus(bits.join(' · ') +
      ' <button type="button" class="near-clear" data-near-clear>Clear</button>', 'is-on');
  }

  /* One error surface for typed lookups and geolocation. If a place is already
     active, keep its status and Clear beside the error instead of replacing it. */
  function showNearError(message) {
    var input = document.getElementById('near-q');
    if (input) input.disabled = false;
    var html = '<span class="near-error">' + esc(message) + '</span>';
    if (S.place) {
      html += ' Still showing distances from <strong>' + esc(S.place.name) + '</strong>.' +
        ' <button type="button" class="near-clear" data-near-clear>Clear</button>';
    }
    setNearStatus(html, 'is-error');
    focusNearInput();
  }

  function nearProgress(message) {
    var html = esc(message);
    if (S.place) {
      html += ' Still showing distances from <strong>' + esc(S.place.name) + '</strong>.' +
        ' <button type="button" class="near-clear" data-near-clear>Clear</button>';
    }
    setNearStatus(html, 'is-on');
  }

  function lookupErrorMessage(query, err) {
    var raw = String((err && err.message) || '');
    if (raw.toLowerCase().indexOf('no match') >= 0 ||
        raw.toLowerCase().indexOf('not found') >= 0) {
      return 'Could not find \u201c' + query + '\u201d. ' +
        'Try a suburb name, or \u201cstreet, suburb\u201d.';
    }
    return 'Could not look up \u201c' + query + '\u201d right now. ' +
      'Try a suburb name, or \u201cstreet, suburb\u201d.';
  }

  function setPlace(place, persist) {
    S.place = place;
    // Sorting by distance is why a location is useful; only do it until the
    // user has expressed a preference of their own.
    if (!S.sortSaved) S.sort = 'near';
    try {
      // Typed places are worth remembering; precise GPS coordinates are not
      // written to disk at all.
      if (persist) localStorage.setItem('cinemelb-place', JSON.stringify(place));
      else localStorage.removeItem('cinemelb-place');
      // Asking for a place cancels an earlier "not now" from Clear.
      localStorage.removeItem('cinemelb-nolocate');
    } catch (e) { /* private mode */ }
    var input = document.getElementById('near-q');
    if (input && place.source !== 'geolocation') input.value = place.name;
    renderNear();
    render();
  }

  function clearPlace() {
    S.nearRequestSeq = (S.nearRequestSeq || 0) + 1;
    S.place = null;
    if (!S.sortSaved && sortNeedsPlace(S.sort)) S.sort = 'soonest';
    // Distance ordering and the drive-time filter are meaningless without a
    // place, and leaving either set would keep hiding or reordering sessions
    // behind a control that is no longer visible.
    if (sortNeedsPlace(S.filmSort)) S.filmSort = 'soonest';
    S.filters.within = 0;
    try {
      localStorage.removeItem('cinemelb-place');
      // Clear is an explicit "not now": do not silently locate again on the
      // next load. Tapping Near me or typing a place removes this flag.
      localStorage.setItem('cinemelb-nolocate', '1');
    } catch (e) { /* private mode */ }
    var input = document.getElementById('near-q');
    if (input) {
      input.value = '';
      input.disabled = false;
    }
    renderNear();
    render();
    // renderNear replaces the focused Clear button before the render focus
    // snapshot runs, so put focus back on the place input explicitly; on mobile
    // that also reveals the folded address field.
    focusNearInput();
  }

  /* iOS Safari's failure modes are worth naming: a permission that was denied
     once never prompts again, an in-app browser (Messages, Instagram) blocks
     location outright, and a page not on HTTPS gets nothing at all. */
  function geoHint() {
    var ua = navigator.userAgent || '';
    if (/FBAN|FBAV|Instagram|Line\/|Twitter|Snapchat|Pinterest|WhatsApp/i.test(ua)) {
      return ' This looks like an in-app browser, which usually blocks location — open the site in Safari or Chrome.';
    }
    if (/iPhone|iPad|iPod/i.test(ua)) {
      return ' On iPhone: Settings → Privacy & Security → Location Services must be on, and allow location for this site (tap aA → Website Settings).';
    }
    if (/Android/i.test(ua)) {
      return ' On Android, allow location for this site from the padlock menu in the address bar.';
    }
    return ' Allow location for this site in your browser settings.';
  }

  function requestLocation() {
    var btn = document.getElementById('near-me');
    var input = document.getElementById('near-q');
    var seq = S.nearRequestSeq = (S.nearRequestSeq || 0) + 1;

    function offerAddress(message) {
      showNearError(message + ' You can type a suburb or address instead.');
    }

    if (!window.isSecureContext) {
      offerAddress('The browser only shares your location over HTTPS.');
      return;
    }
    if (!navigator.geolocation) {
      offerAddress('This browser has no location support.');
      return;
    }
    if (input) input.disabled = false;

    // A prompt the user never answers can leave the callback pending forever
    // (common in in-app browsers), which looks exactly like a dead button.
    var settled = false;
    var timer = setTimeout(function () {
      if (settled) return;
      finish();
      if (seq !== S.nearRequestSeq) return;
      offerAddress('Still waiting for the browser to answer the location request.' + geoHint());
    }, 15000);

    function finish() {
      if (settled) return false;
      settled = true;
      clearTimeout(timer);
      if (btn) btn.disabled = false;
      return true;
    }

    if (btn) btn.disabled = true;
    nearProgress('Asking your browser for your location\u2026');

    navigator.geolocation.getCurrentPosition(function (pos) {
      if (!finish() || seq !== S.nearRequestSeq) return;
      setPlace({
        name: 'your location',
        lat: pos.coords.latitude,
        lon: pos.coords.longitude,
        source: 'geolocation'
      }, false);
    }, function (err) {
      if (!finish() || seq !== S.nearRequestSeq) return;
      var code = err && err.code;
      if (code === 1) {
        offerAddress('Location permission was denied.' + geoHint());
      } else if (code === 2) {
        offerAddress('The browser could not work out where you are right now.');
      } else if (code === 3) {
        offerAddress('The location request timed out.');
      } else {
        offerAddress('Could not get your location' +
          (err && err.message ? ' (' + err.message + ')' : '') + '.');
      }
    }, { enableHighAccuracy: false, timeout: 12000, maximumAge: 120000 });
  }

  /* A returning visitor who already allowed location should not have to tap
     again. Browsers expose that decision through Permissions, so the app can
     read a position on load without a surprise prompt. First-time visitors are
     left alone; the near bar is one tap away. The coordinates are never
     persisted (D-023). */
  function autoLocate() {
    if (S.place || !window.isSecureContext || !navigator.geolocation ||
        !navigator.permissions || !navigator.permissions.query) return;
    try {
      if (localStorage.getItem('cinemelb-nolocate')) return;
    } catch (e) { /* private mode */ }
    navigator.permissions.query({ name: 'geolocation' }).then(function (status) {
      if (status.state !== 'granted' || S.place) return;
      navigator.geolocation.getCurrentPosition(function (pos) {
        if (S.place) return;
        setPlace({
          name: 'your location',
          lat: pos.coords.latitude,
          lon: pos.coords.longitude,
          source: 'geolocation'
        }, false);
      }, function () { /* stay unplaced; no error message for a silent try */ },
      { enableHighAccuracy: false, timeout: 8000, maximumAge: 300000 });
    }).catch(function () { /* permission query unsupported */ });
  }

  /* A typed place folds the address field away on mobile; on desktop the field
     stays inline and keeps focus so another place can be typed straight away. */
  function afterTypedPlace(place, restoreFocus) {
    setPlace(place, true);
    S.nearOpen = false;
    syncControls();
    var input = document.getElementById('near-q');
    if (!restoreFocus) return;
    if (input && input.getClientRects().length) focusNearInput();
    else focusIfPresent('#near-toggle');
  }

  function submitNear(event) {
    if (event) event.preventDefault();
    var input = document.getElementById('near-q');
    var q = input ? input.value.trim() : '';
    if (!q) return;

    var seq = S.nearRequestSeq = (S.nearRequestSeq || 0) + 1;
    if (input) input.disabled = false;

    var coords = parseLatLon(q);
    if (coords) { afterTypedPlace(coords, true); return; }

    var hit = bundlePlace(q);
    if (hit) { afterTypedPlace(hit, true); return; }

    var restoreNearFocus = !!input && document.activeElement === input;
    if (input) input.disabled = true;
    nearProgress('Looking up “' + q + '”…');
    geocodeRemote(q).then(function (place) {
      if (seq !== S.nearRequestSeq) return;
      if (input) input.disabled = false;
      afterTypedPlace(place, restoreNearFocus);
    }).catch(function (err) {
      if (seq !== S.nearRequestSeq) return;
      if (input) input.disabled = false;
      showNearError(lookupErrorMessage(q, err));
    });
  }

  // ------------------------------------------------------------- utilities
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /* Small inline icons. They are decorative: every call site pairs them with
     visible text, so the SVG stays out of the accessibility tree. */
  var UI_ICONS = {
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 11h18"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
    film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    screen: '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    curtain: '<path d="M3 3h18M5 3v18M19 3v18M5 3c4 4 5 11 2 18M19 3c-4 4-5 11-2 18"/>',
    flame: '<path d="M12 3c1.6 3.4 4.5 5.4 4.5 9.4a4.5 4.5 0 0 1-9 0c0-1.6.6-2.9 1.6-4 .2 1.4.9 2.4 1.9 2.9C10.5 8.2 11.1 5.5 12 3z"/>',
    trendUp: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    bars: '<path d="M4 20V10M10 20V4M16 20v-7M2 20h20"/>',
    sparkle: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/><path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/>',
    ticket: '<path d="M3 8a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2a2 2 0 0 0 0 4v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2a2 2 0 0 0 0-4V8z"/><path d="M15 6v12" stroke-dasharray="2 3"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    pin: '<path d="M12 21s7-5.7 7-11a7 7 0 1 0-14 0c0 5.3 7 11 7 11z"/><circle cx="12" cy="10" r="2.3"/>',
    locate: '<circle cx="12" cy="12" r="6.5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/><circle cx="12" cy="12" r="2" fill="currentColor" stroke="none"/>',
    sliders: '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="15.5" cy="7" r="2.5"/><circle cx="8.5" cy="17" r="2.5"/>',
    eye: '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="2.5"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    star: '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.2 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 9.7l5.9-.8L12 3.5z"/>',
    commit: '<circle cx="12" cy="12" r="3.5"/><path d="M3 12h5.5M15.5 12H21"/>',
    wheelchair: '<circle cx="12" cy="4.2" r="1.8"/><path d="M11 7.5v5.2h4.6l2.2 5.1M15.6 12.7h2.9"/><circle cx="10" cy="17" r="3.8"/>',
    github: '<path fill="currentColor" stroke="none" d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12"/>'
  };
  function uiIcon(name) {
    var body = UI_ICONS[name];
    if (!body) return '';
    return '<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false" ' +
      'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" ' +
      'stroke-linejoin="round">' + body + '</svg>';
  }

  /* Scraped strings reach href attributes; escaping HTML does not stop a
     javascript: or data: URL, so the scheme is the control. */
  function safeHref(u) {
    u = String(u == null ? '' : u).trim();
    if (/^https?:\/\//i.test(u)) return u;
    return /^#\/day\/\d{4}-\d{2}-\d{2}$/.test(u) || /^#\/cinema\/[^?#]+$/.test(u) ? u : '';
  }

  function hasAttrs(row, wanted) {
    var set = S.bundle.attrs[S.rowAttr[row]];
    if (!set) return false;
    for (var i = 0; i < wanted.length; i++) {
      if (set.indexOf(wanted[i]) >= 0) return true;
    }
    return false;
  }

  /* Minutes from now on one absolute timeline: listing-day index * 1440 plus
     the (possibly shifted) minute. Negative means the session has started. */
  function minutesUntil(row) {
    return (S.rowDate[row] * 1440 + S.rowMinute[row]) -
           (S.today * 1440 + S.nowMinute);
  }

  /* A session is past when its start time has gone, on the day it belongs to.
     Days before today are entirely past even though the bundle still carries
     them, which is why this compares the date index and not just the clock. */
  function isPast(row) {
    return minutesUntil(row) < 0;
  }

  function isTooSoon(row) {
    var d = minutesUntil(row);
    return d >= 0 && d < LEAD_MINUTES;
  }

  /* The card highlights sessions in the next hour, not just the 20-minute
     catchability floor: "soon" is what makes the collapsed row worth scanning. */
  function isSoonShowing(row) {
    var d = minutesUntil(row);
    return d >= 0 && d < 60;
  }

  /* "Leaves time to get there" is travel-aware once a place is set: a session
     five minutes away across town is not catchable, while one five minutes
     away next door is. The fixed LEAD_MINUTES stays the floor. */
  function leavesTooLittleTime(row) {
    var lead = LEAD_MINUTES;
    if (S.place) {
      var km = kmTo(S.rowCinema[row]);
      if (km != null) lead = Math.max(lead, driveMinutes(km) + 5);
    }
    var d = minutesUntil(row);
    return d >= 0 && d < lead;
  }

  /* Cinema rows carry a derived "independent" tag (export._cinema_tags), so
     the chain/indie split is data, not a brand list duplicated in the app. */
  function cinemaKind(cinemaIdx) {
    var tags = S.cinemas[cinemaIdx] && S.cinemas[cinemaIdx][5];
    return tags && tags.indexOf('independent') >= 0 ? 'indie' : 'chain';
  }

  /* Real chain wordmarks, inlined as path data: no extra request, no
     hotlink, and currentColor so one asset serves both themes. Sourced
     from each chain's own site (see SPEC D-029). */
  var CHAIN_LOGOS = {
    Village: ['0 0 196 18', ['M13.134 15.79c-.433.776-.648.885-1.49.885h-1.577c-.518 0-.951-.243-1.188-.686L.062.309H2.33l8.773 15.658c.194.22.432.376.757.376.432 0 .648-.09.929-.466L21.562.31h.302zm1.039-2.858c-.454.82-.606.863-1.49.863h-1.6c-.517 0-.929-.22-1.187-.686L2.72.309h2.226l7.238 12.778c.108.22.366.444.69.444.476 0 .736-.134.951-.51L20.978.31h.323zm1.014-2.924c-.454.798-.605.885-1.447.885h-1.642c-.496 0-.93-.22-1.187-.686L5.334.31h2.268l5.575 9.878c.173.242.454.443.736.443.475 0 .714-.111.95-.509l5.511-9.81h.324zm1.06-2.833c-.454.797-.67.884-1.514.884h-1.577c-.518 0-.93-.266-1.166-.686L7.992.31h2.29l3.912 7.042c.194.242.454.421.757.421.454 0 .712-.155.93-.53L19.792.31h.323zm1.015-2.88c-.454.82-.585.885-1.49.885h-1.6c-.517 0-.908-.2-1.189-.686L10.673.31h2.225l2.334 4.164c.173.22.454.444.757.444.476 0 .714-.134.93-.487L19.232.312h.303zm1.017-2.812c-.454.754-.606.82-1.405.82h-1.665c-.518 0-.909-.2-1.166-.621L13.286.31h2.268l.712 1.284c.194.267.454.444.757.444.475 0 .712-.112.95-.51l.67-1.216h.303zM24.826.31h3.113l4.3 12.447L36.539.31h3.112l-6.18 16.37h-2.443zm15.694 0h2.96v16.37h-2.96zm7.807 16.37c-1.578 0-2.962-1.329-2.962-2.946V.31h2.962v13.422h4.884v2.945h-4.884zm8.836 0c-1.577 0-2.961-1.329-2.961-2.946V.31h2.961v13.422h4.885v2.945h-4.885zM68.34 9.504l1.707-4.962 1.708 4.962zm-6.117 7.176h3.264l1.772-4.23h5.662l1.729 4.23h3.264L71.192.31h-2.313zM85.164 2.948c-1.362 0-2.68.509-3.694 1.418-1.102.996-1.838 2.613-1.838 4.12 0 1.375.605 2.837 1.535 3.811 1.08 1.174 2.592 1.838 4.127 1.838.367 0 .736-.044 1.081-.133V8.329h2.962v7.709a8.74 8.74 0 0 1-4.128 1.04c-4.603 0-8.536-3.678-8.536-8.485C76.673 3.765 80.585 0 85.167 0a8.3 8.3 0 0 1 4.193 1.151v3.966c-.953-1.35-2.597-2.17-4.196-2.17m9.071 13.733c-1.578 0-2.962-1.329-2.962-2.946V.31h8.582v2.945h-5.62v3.764h5.38v2.946h-5.38v3.764h5.62v2.946h-5.62zm22.621-13.732c-2.918 0-5.25 2.591-5.25 5.648 0 2.902 2.419 5.537 5.274 5.537 1.06 0 2.011-.333 2.853-.888v3.324a8.2 8.2 0 0 1-2.81.509c-4.582 0-8.279-3.92-8.279-8.594 0-4.63 3.74-8.484 8.191-8.484.994 0 1.968.177 2.895.53v3.303c-.842-.553-1.857-.885-2.874-.885m4.01-2.638h2.962v16.37h-2.962zm4.868 0h3.328l6.655 11.96V.31h2.962v16.37h-3.286l-6.7-11.917V16.68h-2.962V.31zm18.048 16.37c-1.578 0-2.961-1.329-2.961-2.946V.31h8.581v2.945h-5.62v3.764h5.381v2.946h-5.381v3.764h5.62v2.946h-5.62zM151.329.31h4.042l4.279 12.515L163.995.31h4.021v16.37h-2.962V4.409l-4.127 12.27h-2.507l-4.127-12.27v12.27h-2.962V.31zm24.127 9.194 1.707-4.962 1.708 4.962zm-6.117 7.176h3.264l1.772-4.23h5.662l1.729 4.23h3.264L178.308.31h-2.313zm18.721-4.605c0 1.307 1.039 2.06 2.226 2.06 1.124 0 2.074-.862 2.074-2.06 0-1.794-1.468-2.325-2.788-2.768-1.06-.354-1.966-.665-2.768-1.506a4.72 4.72 0 0 1-1.253-3.146c0-2.681 2.162-4.652 4.711-4.652 2.465 0 4.691 2.082 4.669 4.652h-3.046c-.043-1.018-.866-1.707-1.793-1.707-.972 0-1.577.754-1.577 1.729 0 1.195 1.059 1.66 2.01 1.992 1.124.4 2.204.754 3.113 1.506 1.144.952 1.686 2.125 1.686 3.72a5.167 5.167 0 0 1-5.187 5.183c-2.722 0-5.166-2.147-5.166-5.005h3.089z']],
    Reading: ['0 0 111 31', ['M40.623 8.462c1.05 0 1.655-.51 1.655-1.323v-.032c0-.876-.636-1.322-1.671-1.322h-2.023v2.677zm-5.127-5.353h5.27c1.704 0 2.882.446 3.63 1.21.653.638.987 1.498.987 2.597v.032c0 1.704-.907 2.836-2.292 3.425l2.658 3.887h-3.566l-2.245-3.377h-1.354v3.377h-3.088zm11.447 0h8.964v2.628H50v1.689h5.35v2.437H50v1.769h5.987v2.628h-9.044zm17.179 6.753-1.242-3.17-1.257 3.17h2.5zM61.416 3.03h2.977l4.745 11.231h-3.312l-.812-1.991h-4.299l-.796 1.991H56.67zm13.151 8.49c1.847 0 3.073-1.02 3.073-2.82v-.03c0-1.784-1.226-2.82-3.073-2.82h-1.258v5.671h1.258zM70.22 3.11h4.299c3.98 0 6.29 2.294 6.29 5.512v.031c0 3.219-2.341 5.608-6.354 5.608H70.22zm12.244 11.15h3.104V3.11h-3.104zm5.142-11.151h2.882l4.585 5.894V3.11h3.058v11.15h-2.707l-4.76-6.117v6.117h-3.058zm12.116 5.606v-.032c0-3.25 2.548-5.798 6.003-5.798 1.958 0 3.343.605 4.521 1.624l-1.815 2.183c-.796-.669-1.592-1.051-2.69-1.051-1.608 0-2.85 1.354-2.85 3.059v.031c0 1.8 1.257 3.09 3.025 3.09.748 0 1.321-.158 1.783-.461v-1.354h-2.197V7.744h5.127v5.019a7.54 7.54 0 0 1-4.84 1.72c-3.471 0-6.067-2.39-6.067-5.767M35.217 22.784v-.031c0-3.25 2.5-5.799 5.875-5.799 2.277 0 3.742.956 4.73 2.326l-2.325 1.8c-.637-.797-1.37-1.306-2.436-1.306-1.56 0-2.66 1.322-2.66 2.947v.032c0 1.673 1.1 2.979 2.66 2.979 1.162 0 1.847-.542 2.515-1.354l2.325 1.656c-1.05 1.45-2.468 2.518-4.936 2.518-3.184 0-5.748-2.438-5.748-5.768m12.069 5.545h3.104V17.177h-3.104zm5.142-11.152h2.882l4.586 5.895v-5.895h3.057v11.152h-2.707l-4.76-6.118v6.118h-3.058zm12.499 0h8.963v2.629h-5.907v1.688h5.35v2.438h-5.35V25.7h5.987v2.629h-9.043zm10.619 0h3.264l2.659 4.317 2.659-4.317h3.264v11.152h-3.073v-6.404l-2.85 4.364h-.064l-2.834-4.333v6.373h-3.025zm20.379 6.755-1.242-3.17-1.257 3.17zm-2.706-6.835h2.977l4.745 11.232h-3.312l-.812-1.992h-4.299l-.796 1.992h-3.248zm7.801 9.575 1.72-2.055c1.098.876 2.324 1.338 3.614 1.338.828 0 1.273-.287 1.273-.765v-.032c0-.461-.366-.717-1.879-1.067-2.372-.542-4.203-1.21-4.203-3.505v-.032c0-2.07 1.64-3.568 4.315-3.568 1.895 0 3.375.51 4.586 1.481L108.9 20.65c-1.019-.717-2.134-1.1-3.12-1.1-.749 0-1.115.32-1.115.718v.031c0 .51.382.733 1.926 1.084 2.564.557 4.156 1.386 4.156 3.473v.032c0 2.278-1.8 3.632-4.506 3.632-1.974 0-3.853-.622-5.222-1.848M12.955.812l-.003.004c-.83.578-1.92 1.577-2.496 2.12-.04.038-.113.112-.113.112-.048.072-1.331 3.392-1.508 3.854l-8.28 3.286-.498.212.293 1.75.798-.325c0-.002 5.271-2.113 6.845-2.743L.206 29.262c-.01.036-.101.612-.101.612l.016.2c.046.234.148.734.665.806a.75.75 0 0 0 .779-.444c.039-.075 7.324-15.382 7.602-16.005l1.029-2.224 2.193-4.778c.056-.017.11-.036.11-.036 1.999-.67 6.557-2.201 8.685-2.213-1.04 1.55-4.937 5.66-7.936 8.367l-.424.394c-1.52 1.372-2.559 2.475-3.085 3.277-.27.411-.407.75-.417 1.033l-.024.19c0 .353.18.713.485.966.26.228 2.805 3.478 3.02 3.791.204.262.797.93 1.738 1.482a16 16 0 0 0 4.554 1.793c2 .444 3.258.671 4.341.785 1.367.143 5.927.26 7.904.167l.982-.045-.373-.906c-.002-.001-6.305-15.182-6.305-15.182l-.367-.937-.72.52c-1.05.755-4.45 3.18-5.688 3.915 0 0-.674.378-1.41.788l5.972-5.157c1.464-1.261 4.512-3.885 5.182-5.83.014-.06.1-.692.1-.692 0-.472-.154-.868-.459-1.176-.899-.92-2.805-.89-7.281.11-.037.01-5.892 1.846-7.57 2.372.97-2.142 1.538-3.452 1.659-3.824l.094-.499a.76.76 0 0 0-.314-.648c-.508-.377-1.026-.018-1.887.578', 'm25.002 11.549-.043-.114s-4.283 3.087-5.74 3.95c-1.45.861-4.464 2.586-5.35 2.699l-.058.027.095-.09-.208-.23c.022-.024.247-.276.465-.488l.198.22.454-.394-.19-.206.501-.487.125.135s6.322-5.419 7.23-6.236c.906-.816 4.784-3.943 5.477-5.97.51-2.08-2.165-1.903-6.838-.857a217 217 0 0 0-8.995 2.845c1.131-2.483 2.131-4.714 2.282-5.183.198-.62-.06-.483-1.058.214-.999.694-2.45 2.086-2.45 2.086L9.368 7.43C6.18 8.694.975 10.76.827 10.822l.062.364s5.078-2.062 8.312-3.323L.86 29.49s-.093.304-.061.455c.029.152.06.363.15.18.092-.18 7.345-15.43 7.59-15.973.133-.303 1.815-3.927 3.35-7.282 2-.667 7.371-2.529 9.622-2.37 0 0 .937.06.272 1.026-1.056 1.605-5.095 5.842-8.073 8.534l-.42.391.23.247c-.117.121-.28.279-.465.466l-.26-.29a31 31 0 0 0-.437.41l.28.31c-.157.16-.314.326-.466.49l-.292-.329q-.196.2-.394.41l.307.343c-.156.17-.293.327-.42.473l-.309-.348q-.183.21-.353.425l.308.343c-.125.15-.233.289-.336.423l-.29-.34a5 5 0 0 0-.208.313l.291.325a1.2 1.2 0 0 0-.179.574 3 3 0 0 1-.283-.365c-.07.117-.004.368.21.548.358.287.978.35 2.367-.039 0 0 .212-.06.334.06 0 0 .24.274.262.35.022.08.054.184-.084.207-.133.021-1.055.198-1.92.08-.342-.086-.516-.166-.693-.318 0 0 .058.118.252.262.2.142.367.3.88.385.54.087 1.624-.036 1.691-.045.07-.012.187-.043.284.09.137.185 2.043 2.938 2.156 3.178.11.238.205.374-.15.271-.352-.103-.692-.137-1.544-.578-.847-.445-1.235-.739-1.302-.794 0 0 .328.364.465.462.138.105 1.327 1.036 2.802 1.398 0 0 .306.08.374.203.07.126.25.478.25.478s.134.24-.15.126c-.283-.114-2.321-.91-3.027-1.829 0 0-.158-.123-.088 0 0 0 .543.692 1.507 1.26a15.4 15.4 0 0 0 4.354 1.713c1.836.41 3.131.654 4.265.773 1.298.135 5.826.257 7.799.166 0 0-6.21-14.963-6.306-15.189m.394 3.54c.29.046.38.439.38.439l2.829 6.641c.044.105.27.453.208.74-.06.287-.194.273-.528.348-.331.076-3.099.47-3.37.502-.273.028-.894.134-1.104.012-.213-.12-.453-.649-.453-.649l-2.482-4.993s-.15-.212-.196-.468c-.044-.258.33-.348.33-.348s3.418-1.815 3.573-1.907c.15-.09.527-.362.813-.317m-2.57-1.334c.388-.26.757-.506 1.06-.718 0 0 .147-.104.299-.093s.235.068.297.179c.058.108.31.537.31.537s.089.149.05.257c0 0-.005.157-.16.279a9 9 0 0 1-1.202.798s-.132.087-.26.059a.5.5 0 0 1-.198-.13s-.278-.379-.33-.508c-.023-.066-.076-.149-.068-.329.01-.177.202-.331.202-.331m-2.657 1.794c.039-.095.287-.26.287-.26.057-.03.402-.25.588-.366 0 0 .217-.137.337-.13.19.008.285.166.285.166l.264.42s.138.16.079.329a.42.42 0 0 1-.17.227c-.248.15-.53.311-.82.47 0 0-.103.049-.255.049-.15 0-.328-.22-.328-.22l-.216-.377s-.11-.17-.051-.308m-1.828.945.516-.278c.088-.041.157-.08.257-.09.1-.012.25.12.289.17.04.05.229.348.229.348s.11.18.089.287c-.02.11-.108.158-.108.158s-.468.23-.557.28a.64.64 0 0 1-.33.09c-.118-.01-.217-.14-.217-.14s-.228-.277-.258-.349c-.032-.068-.09-.129-.1-.257-.011-.13.19-.219.19-.219m-1.82.965c.02-.08.3-.209.458-.29a.7.7 0 0 1 .367-.099c.118 0 .28.26.328.339.05.079.24.29.189.408s-.16.157-.16.157c-.137.082-.454.23-.606.221a.34.34 0 0 1-.23-.12l-.306-.437s-.06-.099-.04-.179m-1.231.5.255-.116s-.028-.026.147-.073a.32.32 0 0 1 .283.056s.209.28.337.468c.13.189-.049.26-.049.26s-.16.068-.39.128c-.225.06-.314-.09-.314-.09s-.22-.258-.33-.418c-.112-.159.06-.216.06-.216zm-.897.344a.54.54 0 0 1 .26-.04c.078.01.126.093.126.093s.26.326.31.383c.048.062.028.162-.02.192s-.307.129-.398.139c-.087.01-.2-.078-.2-.078l-.226-.31s-.092-.11-.107-.2c-.021-.089.146-.138.255-.179m2.717-6.39 1.03 1.117-.3.256-1.03-1.117zm-1.3 1.121 1.088 1.207-.406.35-1.086-1.212zm-1.102 1.102 1.088 1.207-.452.394-1.088-1.206zm-.956.816 1.112 1.199-.483.498-1.103-1.236c.181-.18.345-.34.474-.46zm-2.947 3.972c-.052-.08-.204-.335-.104-.552l.476.534q-.22.03-.372.018m.77-.084q-.005.005-.015.004l-.728-.848c.146-.182.24-.32.333-.428l1.005 1.124a9 9 0 0 1-.595.148m1.123-.378-1.152-1.288c.124-.122.272-.279.44-.446l1.12 1.251a9 9 0 0 0-.408.483m-.314-2.144.47-.482 1.113 1.243-.47.485zm1.478 2.983a.3.3 0 0 1-.303-.091l-.268-.34c-.172-.188.018-.24.018-.24l.215-.046c.212-.046.264.098.264.098s.23.318.267.427c.04.11 0 .14-.193.192m2.78 4.288c-.27-.06-.363-.24-.482-.422-.123-.18-2.027-3.177-2.027-3.177s-.212-.212.09-.303c.302-.092 1.38-.317 1.38-.317s.286-.181.647.574l1.965 3.252s.393.538.26.607c-.123.058-1.558-.152-1.832-.214zm1.042 1.407c-.078.02-.22-.009-.365-.07-.153-.06-.231-.248-.231-.248s-.176-.278-.268-.467.245-.074.245-.074.122.024.22.051c.102.027.142.13.142.13s.219.42.247.5c.029.08.088.16.01.178m1.224.329c-.03.028-.161-.003-.161-.003s-.19-.036-.33-.081c-.144-.047-.246-.254-.246-.254l-.228-.417s-.054-.12-.051-.18c.005-.092.17-.047.17-.047s.098.008.299.051a.58.58 0 0 1 .315.235s.12.26.181.377c.061.12.118.27.051.319m1.478.25c-.058.06-.19.037-.19.037s-.138-.017-.384-.069a.5.5 0 0 1-.338-.268s-.24-.416-.298-.626c-.053-.18.176-.113.176-.113l.36.04c.111.006.15.01.243.073a.46.46 0 0 1 .143.168s.17.347.2.399c.03.048.149.298.088.358zm1.72.235c-.07.082-.21.067-.21.067s-.15-.027-.485-.07c-.337-.045-.468-.392-.468-.392l-.179-.437c-.04-.1-.068-.189-.018-.27.05-.079.406-.05.527-.038.117.01.258.048.437.147.179.1.257.447.299.538.039.091.168.376.097.455m.101-1.872s-1.784.004-2.421-.016c-.526-.014-.723-.42-.723-.42l-2.343-4.01c-.332-.424.09-.5.09-.5s.83-.287 1.15-.395c.316-.105 1.21-.468 1.482-.513.164-.027.32.348.32.348l2.627 5.007c.317.604-.182.5-.182.5zM24.194 26c-.099.121-.192.096-.192.096s-.197-.005-.435-.028c-.237-.023-.346-.048-.467-.136a1.4 1.4 0 0 1-.237-.248l-.27-.678c0-.05-.037-.098 0-.177.042-.08.15-.091.15-.091s.317-.01.449 0c.127.012.356-.02.584.14.23.158.28.477.339.618.06.138.178.385.08.504zm2.249.146c-.32-.005-.71-.005-.71-.005s-.293.025-.494-.2c-.241-.264-.358-.736-.387-.824-.032-.09-.041-.269.02-.328.056-.06.117-.091.245-.086.133.005.833-.045.833-.045s.262.01.348.112c.09.097.128.146.18.247 0 0 .201.446.252.706.05.258.028.43-.287.423m3.107-.064s-.757.059-.974.051c-.217-.005-.387-.021-.536-.113-.15-.088-.177-.229-.177-.229l-.308-.883c0-.03-.06-.149.007-.29.071-.14.262-.167.262-.167s.762-.079 1.055-.104a.68.68 0 0 1 .512.14c.14.102.17.25.17.25s.148.468.191.596c.036.13.176.362.05.559-.132.199-.252.19-.252.19']],
    Hoyts: ['0 0 133 40', ['M5.61377 11.5927H0V17.1916H5.61377V11.5927Z', 'M5.61377 0H0V5.59892H5.61377V0Z', 'M5.61377 23.1674H0V28.7663H5.61377V23.1674Z', 'M5.61377 34.3831H0V39.982H5.61377V34.3831Z', 'M67.9928 40H77.6958V23.5262L85.5695 0H76.1355L72.7636 14.0691L69.32 0H59.9219L67.9928 23.5262V40Z', 'M87.7754 8.21893H94.1245V40H103.469V8.21893H109.818V0H87.7754V8.21893Z', 'M125.548 17.2095C122.624 14.4459 120.311 12.9026 120.311 9.86989V9.13414C120.307 8.90389 120.352 8.67547 120.443 8.46387C120.534 8.25228 120.668 8.06229 120.837 7.90638C121.007 7.75046 121.207 7.63216 121.426 7.55922C121.644 7.48629 121.875 7.46037 122.104 7.48317H123.198C123.419 7.47328 123.64 7.50893 123.846 7.58793C124.053 7.66692 124.241 7.78757 124.399 7.94239C124.557 8.0972 124.682 8.28288 124.765 8.48789C124.849 8.69289 124.889 8.91286 124.884 9.13414V12.7232H132.74V8.09331C132.707 5.93536 131.827 3.87697 130.29 2.36269C128.753 0.848403 126.682 -0.000252032 124.525 5.6145e-08H119.719C117.59 0.0372472 115.56 0.903562 114.059 2.41485C112.559 3.92613 111.707 5.96325 111.684 8.09331V10.9646C111.684 16.1866 115.773 19.9372 119.216 22.8264C122.068 25.4464 124.382 27.4562 124.382 30.148V31.2427C124.387 31.4608 124.347 31.6777 124.266 31.8802C124.185 32.0828 124.064 32.2667 123.909 32.421C123.755 32.5753 123.571 32.6967 123.369 32.778C123.167 32.8592 122.95 32.8986 122.732 32.8937H120.938C120.486 32.8951 120.051 32.7259 119.718 32.4198C119.386 32.1137 119.181 31.6933 119.145 31.2427V27.2768H111.684V32.1041C111.672 33.1367 111.865 34.1615 112.252 35.1189C112.638 36.0764 113.211 36.9476 113.937 37.682C114.662 38.4164 115.527 38.9994 116.479 39.3973C117.431 39.7952 118.453 40 119.486 40H124.992C127.094 40.0048 129.114 39.1773 130.609 37.6981C132.104 36.2188 132.954 34.2079 132.973 32.1041V29.3405C132.973 23.9569 129.063 20.3679 125.512 17.2095', 'M24.2842 16.8147H19.4237V0H10.4561V40H19.4237V24.6568H24.2842V40H33.6286V0H24.2842V16.8147Z', 'M50.435 31.1171C50.4131 31.586 50.2172 32.0298 49.8854 32.3618C49.5537 32.6937 49.1101 32.8898 48.6414 32.9116H47.9958C47.7718 32.9026 47.552 32.8486 47.3494 32.7527C47.1469 32.6568 46.9657 32.5211 46.8167 32.3536C46.6677 32.1861 46.554 31.9903 46.4823 31.7778C46.4106 31.5654 46.3825 31.3407 46.3995 31.1171V9.13414C46.3843 8.91799 46.4147 8.70104 46.4887 8.49743C46.5628 8.29381 46.6789 8.10809 46.8295 7.95235C46.9801 7.79661 47.1618 7.67434 47.3627 7.5935C47.5636 7.51267 47.7793 7.47507 47.9958 7.48317H48.6414C49.0933 7.48172 49.529 7.65096 49.8615 7.95704C50.194 8.26313 50.3988 8.68351 50.435 9.13414V31.1171ZM59.4027 32.1041V8.11126C59.3844 5.98112 58.5367 3.94208 57.0396 2.42744C55.5425 0.912799 53.5142 0.0419652 51.3855 0L45.1261 0C43.0219 0.0470925 41.0223 0.927653 39.5663 2.44839C38.1102 3.96913 37.3168 6.00577 37.3601 8.11126V32.1041C37.3434 33.135 37.532 34.1589 37.9148 35.1162C38.2976 36.0735 38.867 36.945 39.5898 37.6799C40.3126 38.4148 41.1744 38.9984 42.1249 39.3967C43.0754 39.795 44.0956 40.0001 45.1261 40H51.3855C53.4916 40.0049 55.5147 39.1785 57.0157 37.7003C58.5166 36.222 59.3743 34.2111 59.4027 32.1041Z']],
    Acmi: ['0.00 -0.00 248.00 56.00', ['M40 38.21c0 3.129-.774 10.337-10.11 12.4-4.673 1.035-12.075.159-14.753-4.531-1.456-2.551-1.648-6.196.219-8.59 2.477-3.465 7.635-4.234 11.762-4.785 4.398-.587 8.86-1.015 12.882-2.705v8.21zM0 16.999c4.076.004 16 0 16 0 0-3.005.18-5.81 2.263-8.324 1.794-2.166 4.376-3.248 7.124-3.513 4.553-.438 11.06-.283 13.534 4.22 1.379 2.51 1.594 6.098-.271 8.392-1.07 1.317-2.58 2.223-4.21 2.699-2.587.757-5.384 1.153-8.063 1.415-2.717.265-5.477.62-8.28 1.063a78.753 78.753 0 00-8.345 1.795c-2.76.755-5.214 1.642-7.36 3.148-.872.612-1.65 1.325-2.392 2.105v26h56V0H0v17zM231.999 56h16V0h-16zM128 56h16V22.475c0-9.875 2-17.476 12-17.476s12 7.601 12 17.476V56h16V22.475c0-9.875 2-17.476 12-17.476 9.998 0 12 7.6 12 17.476v33.524h16V0h-96v56zM78.765 12.714c1.329-2.241 3.048-4.074 5.158-5.494 2.108-1.417 4.722-2.222 7.84-2.221 8.243.003 12.951 3.857 14.236 12h14l-.001-17H64V56h56V38.999h-14c-1.285 8.144-5.993 12-14.236 12-3.118 0-5.732-.804-7.84-2.221-2.11-1.42-3.829-3.252-5.158-5.494a23.119 23.119 0 01-2.819-7.315 40.45 40.45 0 01-.824-7.97c.006-2.62.28-5.302.824-7.97a23.119 23.119 0 012.819-7.315']],
  };

  /* Palace publishes only a white-on-alpha PNG, which is exactly a
     mask: alpha gives the shape, currentColor gives the ink. */
  var CHAIN_MASKS = {
    Palace: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAcsAAAA+CAYAAABEKjBZAAAcNklEQVR42u1dd5RV1fX+9tCrgKBEBaREIXZsiSV2USNiQX+igsYYE1tijyX2aDQa0Wg0scUYNQRQsJCoQVEUBAVFQKmOhaICShcYmPl+f9x9F2fO3PtuffPemPOtNevNu++efU+7Z5+9zy6Ag4ODg4NDPYBkD4bjXpJNi/DMFxgfN7hRcnBwcHAoB4b5I5IDSR5O8kySo0huMhjW73N4RlOS3YzvzyZgmLe7UXJwcHBwKEcG2oTkYSTHKcPaSPJOkneR/CXJVgnp7aV0/kzyHJJzmAyPuFFxcHBwcChnxtmK5K0W81pCcqsENEYxOy5yo+Hg4ODgUO5M8yWLeT0Us9yOzAfnm3Qr3JA4ODg4OJQhuujnCgBXAmhD8j2SV5BsXaBcVwBTAHyb8fmd3BA4ODg4OJS7ZLlEJbzuxrV+JF8k+YGeaXYIKXt8DpLlJCdZOjg4ODiUM6NsA2AL/6t/XUReFpFjAZwEoDOAN0k+QrKnReL0HKrxhmOWDg4ODg7ljI4AfJ/LHvaPIjJfRAYDOALASgD3k3ySZEeSpwAYmEMdatwwODg4ODiUs2TZ01CHXhnj/gqS55McSfKrnAx8xjrJ0sHBwcGhnCHG//tE3ixSIyIPiMhAAK9E3L4UwK0AFkbcN9YNg4ODg4NDQwqL1ydB2a4kqwpIjCfrfb30eyXJISTnGfesTOLX6eDg4ODgUGo1LEn+naSQPIrkFjHKP1iAWfa24saebnyfpPcMdqPg4ODg4FDuzLIFyS8MBreJ5Lf6/zySb2kYu1NIHkryMpJj1J2kp9I4KYRZ3qi/dyL5feu555Ec50bAwcHBwaGhMMxxEQY4S0iuDri+huTNJJ8KKfdhIZcVkm1d7zs4ODg4NBRmeSOLhzkkd0xSHyF5AoAv1PGzFYBmAFoD2FavNQfQBJ6DKAEsBzAHwBQR+dwNqYODg4NDEZjlwQCKrRI9X0QejMssmeFBHwF4DMCDIvJtjp10HoAPRGRiTvS2BdACQKWI1JAUESHJRrop6AygJYCpIrK6nifEhQAmiciUenxmBwB7ANgVXvzDlvAccL8F8CWAWQBmiMiSpOcMAPYGUAVglW6uTBNwAmikYyFmZA59fhPdsNEwH28KYKKIrCzDl7ktgJ0A9IQXj7JG6/wZgM8BzBaRZSnoVujmtBrAGhGpsX7vqPN2GwBtALwkIqsC6LQGsDOAxQCWaN9vA6AdgGkisjFj+y8AcDY8E/sZOneq9DndAKwDMMKuv5btDi/253JsNuev0nZV6xyo0Llpz5U65LQfPhORypC67qDjtAjAVwBWaz0J4Hs672aKyKac50hTFT7WiEgVyeYqkDTVa+sy0j8AwHkALhKRb4o0zxsDOBDA4Tp/agBsAvApgHdVcFqhY3okgKdEZE1Ozx4F4Pi0xQH8B8B0AIN1bgXhHwDuFZGpUZX5Ocm/Wsk3fYwkeQnJc0kOIDmI5G9Ivmbd9y3Js3LqnD2U5tSc6LU0nFRXkJxL8hOS80kutNr9sxIkQSXJifXwrOZ6eD0hpppiI8n3NZ/cIE2Zc0jEM/YrgrpkaUTQ5HoPw6XOz2/G7MN3tQ/7kTxG37emEc8YYNBYR3I2yWkkPyL5acA5Te8QOicb96zV96BGv1+RQ19cEdH+r8LGTueWfc60IuNcOaNAXa+z7l2tZ17LjGvHFGG+PKK0Pyf5Wdz6JqD/jNK6tkjz/eKQc0ETq0hOJblev/fKuQ4/1LmfBJPV6OcufQfj4DWSu8Sp0LlWweFR0hrJiVaZx3PomD8a9PbMS3pTxr8uoIMW6jMvJbl1PS+8pnnzzkV8zhW6GJn4SNt9if5dT/JflgWajXuidqAkB5N8JaT8Wt2kTFMT7bf1c6JO6Jkkl1tlRpcJk2xK8nZlgCbGkbyF5FUkryF5t7YpzM9rOcl2Ec/qRPJKksND5ixJztJs860ixmNfksNCaByXU98cQXKDQfdrkkdHqdiUkSwvwGhnkZyi88OcJ9ND5mnPiGf2IXkRyQ9Dnjks5zmzZ5BxiYZluzzrJlDXYL/f38257p1JzjDq/SDJ3Uh2Ux/IXTQp8zz7LLBI79/dMRleNcnRJB9KwCRt3BRVmX2sAlfFbMRwq9wTGTqkGckFBq0bcu7wXwV0zCEllFCWGvX4bRGe0UulEhNjbHPpgHK760JWY5U9IcGzH7XKfkyyZYJF5gMtd2sZMMr9LQmEam3XskCZ1iRP1ZRCJv6dYp7YEsnKsGwLBeicETD3N5HcPac+usWge12Ccv0C6nV2zLIdVSuWeJEmeUPIQts9x3kz0qL/37yPcCz6++S4NlUqzfUk+0bcf41RhwlFegdfjsnobgzQIqTBE4Uq8+MgX5QYjWikO0ATv0jZISfHNfFNSf9oi/4Gkt8r0QJsL14f5Ez/oABmd3pCGlsaTrok2SPJubP17LcSPvtyLfd/JWaUgwKYfs8MNK5LUYeHrDq8nrItswIWhS/1TD9rPx1i0DwqQbl2AdLlQQnKd9Myb6dgCMvCfPByPGIxcUvOc3O8Rf/3OdF9zKD505hl7izmkZJqpKLwdE6M0sedcZnlPRkW/oVq7JG0Q4YHVPiIIqpF5pdwER4d0NaDc5SEclG5GWGnlmXcmLyesPzzWm6/Eo7RKQGq65Ypad2T9pxKz41MPJyyDk+GLAqVSSXVkBBjqSQcPYdlmiMJPQcmyftyklYWF1JtZ5Aqc9Uekdw5ZBwrMtLtY22kWiQIIpB4nUiwaV8ZwdjGB2iz8sDeiBFIvVGC9jwLz8LMx7ZImCJF4/AFHbCfkWO/b4j4Xl+LcFcAPwn46fQ8JhaAkdblS0Tk+ZQkfSvLpJZ2tqXl+oTlPwYwFcCkEo3R7gD+ZVyqBjAwg9W334+zU5RdnrEvfaw0ylcb17vDywvYIsd3CxlSIW1I2KY1AMakeO7igGvfA3BOxrnzY3j5FrOsqVE4JeBadwADMtI93Ph/SlxrXb1vKIAtdQ3KE90BRAUKaAPgR0VYCh6Jwyxju5ToAvKOdXnfhJU6AZ75do31Ip9IslNODV9fxMmbBMcBaBzQ1pNJts9I+0/wXGF8TBCRe9ISU9eHL5Dc36lR2vmkz71ERPYKcjuoJ9xvfb9BRD7KQO9zXdQrc2AmaZnlAv28BsDF1m8/ADA5A8NcCs89xdwYxIW5Dm1KwixFZIKItBGRl1LU2d/QzQHwtXH9InUrS4tr9HM6gLVFmp+DQjYWWYWL3UIyf8TBgwDugucClCfiaD12B9CnCP28K8mr807RZQco2CVheV8Svc6SjFojvZ9NuWKg8VK9YFzfIktbSe4L4DTrch7nGN0AnJ+RRhUajjP0IAD7WxLIHzOSfRRAu5S+cOsjpPa48KXiFiJyP4BbAt7ZSWkYpm5qmujXJciWmknqech/q4u8j54Afp5y7hwKoB88/8OfFmNDrmfCvQDMVaZpMsz+JLtkIN/E+L9vkrkgIvNE5Ioi+KrvUOIl4RckG+fJLBdY39sm0ZP74r+I3GYxEAQwgLSoKIOFeHcAB2lb7wDwfI6q2F9a32eIyJisdRaRjSJS/b/CLAP6cbiIrM/Yh8zQhzUFcv0lgS/lNNc6XQ/gcnsnnZZhGvVsgmzq3G/raZybGf1yt/XblSmly6uNTf88v69zxsn6+aqIjAIw0WJ2WYziVhj/d85x7c2C7Ur8/G4ADs+TediOqEksWf0B8Rf2/8BTWfk4OCefy3JYsH01ie/H+pK1MzwslmNscDSZ/tblF1GeyVzjpOf5YYk2MzsB+LF1eQy+G9gYwMT/iLpndLsC+CDF2dOqHOpoH01EuZodEidlUwj8DUF7EakC8LB1TnZxwrlzmG76Z4jIy/AiFOXucmYwS3+jPSxERZsGb1rfH9Z2lRJdy+DdOaCYzHJagrJ+7rAn9AX+BsCT1j1n5sQsq1E6qbKxITn+U9v6RUBbh6Qgvx8Ae3GbgIaJvwB4m2SzEjx7v4Cd9pQy65+KPMuJyKOoq/7/PoB3ErpWEflsquJurPoBeE0/s/SHrzUYav1+mYanQwJ1LrD5zLJxEcb+RHjGLJXGOe0/4IXxg6E+TcvgnoWn3jXHYyzJB/KwEk6JncrgndulIicm0BvAwdZL80zMsv1VzF0CwIzW8rh166nlFPYsJfqramMxaquabQfY0xO+pIBnoGFjXhm1nTHnQxfdnS8VkVJYK9tO+nNFZEWZzSPmTVBEnoNnTWhqX3oAmJbAr1Ry2tBuSGjkklai9Y3pFmkfzALwZ9S2jL0s5rw9XNfA8SLyonVGnCeG2GuGWqI+lYdwoWfPlwb8dB6AVZqEead6FDDaFUGyXAXP2j4J2ua187HPPe4XkU+QzAR6hKpC/EGbrI7sB+ilTvDMop9qwMzSP0sYZp5fich4DVe1t/GSDkBt14Uo9A6wTlxYwrbaEnwXkgeq9FsREEC9NTzDitNLLBX3DHG3KCd8VgyiIjKJ5B7w3HXa6OWtAMwkeYiI1IcbTyt4VuELLLsHf4PQVDec/QH40lNlyme1DWBqv4dnmOP7015F8jHVABXCtcZZZZ6bB9ve4VD9aq+DTwG40vIiuDxpMgSdB2M0gMlTAZL4EABDSL4H4DYReabI86E7vMD/eWKoiNxIcrGutcm0MgFBCe5N6TA9IcHgdzRibe4X8PvZFu2xGSfbNlbg9Nmovx3StsZz+wb8/ks7LF1C+n8PCAxRKtcYkPxJRmfgJ0tU71etevy1DIzC7IzvZ6Wkc5Yfqi/ivu5W2MlYgcaNEGlbJ6xXZYZ58k3aM0t1uqcd/lGDb5sYGiVV6n3P25lOLDo3ZJwHdyidF0N+t2Myn5/xeb1Doj6ZWJBXjOGYcz8PTNExXpegzNiKBJJBUKDdEZae/01jt4eYxi6NAUwOScf1pCUdHUZyrwYqVfoqo/Ei8l7A70+pNOjjGJK7ZlDNVZTY+te2hv4Gnup5FIDn9G+0XnsF3tnTF8VUNSKd5WmrMpxLjYtJXLVCu8BL1WZiTNKQiTEWwybYbJXqYxI845XROk9GwTP6e03nyuyc1NJNQ1xz7oaXXszHhRHxlG/Uz5uKyDQaYbMhZJjG6W/W97MzzoPZItIHwKnw0nEhxFL1OZLF0vj9oAg094SnXk9y1LWokGS5gOS9GiT315pa6DySt2m2CBM1JK9JMQGmRe2AjDBhPu5voJLlh1GxFvUQ3cRdCeg/ELDjbguUTBo61arPiJjlfqv3P1eiej+TJaZtPe2uzymmZGnFfQ5K6XZtXpKlBpxfaqV7apcwdOW2aZi0ZsEhyW0Cfv+d1eZHIjQoI4JyaFo0rs8wB04w0gy2KTBelUUMF9ovIjXdS0WY+w+zPPCLQswyDio1en/7NFmwjZx/nQrct1dA6p5WDYlZGmqatYUWApIHWG1dFNfQJ0CNy7wySuTELEcmyLtJknNLVG87EPPM/1VmWUC9FxiLVYPMJ2WWLTWvpMks28cse3/azEEaSL1ay3eIGY90t4D73glLJxjALG/OMAf+rTT+EnHfH4p9nKHxY59Mk8YvxbPeLhNmuXMhNd0r8JyzhwK4D8BfATykqoZBAPqISA8RuUlElqfoh9MNw56lBVQBUwCYqW22QjanW5TQt/LZQpaVIvIWahu2bAMvDGAczAi4tmND01Wr8/+0YqsaC+B96/tOJLvhfxgicqRlqe6rJp8pQtCPJMcHkzJYnTYzniMBbf5a170gdau/kB8LzyhvhIhMjWm8lIZh7Arg6BDLeRu2ivbEvDMricgsETkDnvGNHeb01znn5m1XBq/AWBGZWUiyvAvF2ylvRfLbuNkwNKGwiXcaimSpz/SNmI5MISGOS/Csj8vFOCWtZOm7j5SKQYWkbjoDpZUsTyylZBmRtWSK8fuSHCTLNXGDIagWYoc0mTZI/sB4ZscCBoirwjIDGcmF+4aU3zFWyqfout6q5SfFvP8N67lX1/PRxe050e1BcnJAVpr6xnFRO8GmRZa0WgD4JGY2jFGobfyyt7ohlJ2/GoIDLjQGMEtEXolx/zOoHXz5YI35ipj9BCtOZHOgwUkyC0TksxI9ezUA+/zppBJ3SbNy8NNUacJWA+5JcqYmTV5e31oIEZmbMti+zyA/12QBYUkEbLXiVbqQDwCwF4BRIQZ7QF3DoSYpGEZTI2jL0zGL/QM5GvrEwAWo7et6EPJz41oGYH4J373nfR5VKmvJwYa1a5yXYg08qzhkjHJTDCfqKJyZsK1LA1Rep8Z81mOom26ooamsywEPWt+PT2iZnDea5uz7KhkY1HkAbkPdCCvT4AW83lBCS2akCHW3JuK++yxG0E/PSP34wYVc7DahtnV1mni7p8ELm1cNL7pOHIywNi69otx+DIn0+hRz4kvUDgmZl+p0a51PbUo0R5bAC8YAm1mynlRKB2NzlJQkTvfDre+DgqzYEqJNMUOqkfwJNqeNGZmgqC3ZDI6TnFdTSNnnLNdk9bdUNculDUCKz0timQ7AVpldl7EPz1LjtA45uLNUZXTn6Zaxf66FdX5n0N6Ycaxr6mmutIjjhqOb13sDYi4fBeBlEXkjYpNTYdkgJIVvPf+MiCyMOT4rAxI0/DxmwPALUvbn9ALzFRlSKk4ogmYFMeMoHyEii4OYpdRT0HHfTeQNEfkwwQv6X9QOzt4qB+lSEgb4PkxNp3sgWfaKV0UkiXXnC6jt17Ql4mcj+Q1qx3bcARnSdOl5zolInidvEzLkDiV5dRY3oRwY5pWobTQ1kGSW+MQ94Bmn9UR2NezWKevQPC+1rojcBCDIyb41audTjbOJotXWFgnmyZ4kR5PcPmETtk+Q7uw+1M7G0TJEA4EIg6cOCd+BfbA5qH9Sq9Z/BmhHdo6hmdqK5I8y5pycm9M7OFKPpepbq7McwB66aQ4cTNtSqxPyl7R2weaI+cNSkBieMdFpVkf93vDC7x0eo619ARybpq16BmNLl2clyFh+qrW7u4LkkIzBprdPuXO3F+q4OB7ABWl86JBvkm5zkXw8w1l5qwy5+Trk9G7W5JmqTkRuRl2VbFJ1I6252iihJXRfeKEhT0W6tE8VMY9GbMY4SePpFkLnkFi0ceFnPZkjIi8kHJuXUTd4w5kxM45clmI6HGRt9vPCkfWc3/QFAF2DBLmKgN1S1t1rnMFfi/j6dxPDAsz6Byco39rq+M6624+LypBg20G4wtiljET2jUFfkifFfFHeV6ZuRmH6O8k0L4F/htEyYRizrhnVsFON7Belki4/BfBD1DYuG5/UOlbn6KUhsWfTxP2tzpiia7sc++ha1I0hmqR+nbDZ2MZfk5JoId4JyXoUh8kCwHYx/Tofsebw4zHK2KnedoybmFn9Nv2oX6NTDo8tjZ4b4UYyR8fuJJK3JpjfxwLYx6Dxtxxfw3EAvqqH1306gCNF5Di1kUnkjD0nZ6nyQCs6UEVKOjOsen4aFtEihgsKNWNK0ig5o6KypRv0Z2Xos4+sus7W8GBxy+8QENFjnCbbjoqq8rMs0UBIPmGVfT1B2S00fiMzSMR5zt32JMfbsSJJ7h3hHnVOwHx9JYXr0Td5REoheZVBY5ec++gtg/a+Ccr1D3gnd0tQ/vqkkZZIDghyDYhRbrje/3mUlbnGVV0Z0LaLYj7rNaPMrRmDoZgYVuB+0bb5mKF9VYHCR1PrjTIHFeH9u6WIbiH3kIyl7RF94U8GcGGA+uQleMEJmsEzof0og1HPcEt99Di8s4CZZraRQv5Y8Eyg70ZdE+zPVR00TA+360ScgHfudgnq5nxcDGCBqtsWGmeZ1bqT7KLSZ29DlVYpIj3DQkJpW9taZwH3A/gwZlvbwFO73oW6lpBzAdwBYKSIrIrZ/7fDO8uElW/0BWyOx9oYnvXsPiqVBp1r3SsiF0c8a294yYTPRd0z8FnwYiwuBLAa3rmmGJqNLvCMDHpjs9p2qIhcijKAnlkOtdRpX6j6ao72YS8AO2OzYRcCsph0LxTIQ60tT9P3cWDIWLymf9OjVHS6ITwZXnagtoZKdoTOgZn6HlZn6Jvt4Jn4NwNwqIiMi/K1hqfmvjkg80MlgE90rizRd7FCP5vAU0tvoxoeX9uxUPt1U4Fcsn3h2REEhZx8CZ7hzn9EpDKExjHwrD5vEpEbQ9aofkq/f4HmjwUwGcA/bXWfWl3/BV66NBNPqzbu5SjJRzfUg3W9Czqn/FLX3jvsMSf5CeoeuayGFxjmPV0nN8GzeB1g1HMdgKMjDJ7Szq3bABTDV3SDqlyXxK1ItcFlq0kut3YKPoanbOifY3D3XjHoTLTKrCH5tRU5/vqgfGh6X97YF+niGPZA/Ji5PlYHtPXapIY6Gtd3cYI2riP5Msk7VSIdktB5Pg/MRxlBd9+DdOe/KUb955J8lOQpJE8j+aso7YAVD3m97vYX6OdiI6apP0adC9A6yqrPKqWz2rp+TQ59M0RpHZgigEYeOKLA85417tugoSQ/1c+qOJogkk1JjgkzgCF5pkFnhfqfTiP5vn6+q9ohHxfaGw4jgIlfz2qrjaNj9K0ZYGaZzsFZqqny+70qJCbuKo3V+yctVxPR5xt0vrYt4jt3bkQdqlPOl41JbCJE3Rsa6bmML11tqVJghUpTndWp/v00AYDhmVm/rrtE6K7k+/rXFMBlUdxdd3Xbq2S1RHdHa3WX2VlpzgzKO6d1aKUSaFVAPsWWuiP2zdYrAGyhn/ZZG/WZY0VknvWcgQAOUT37Cr23Izyjju4qeVxWKLyf0jlOd9vzdVy+0J1be72+RVhbY47JXlrPHkqvi5En8UvtpymaDWZ1ArpdVYJZDOBrlRo3aLsbG4YcbXXcawLO1DpqnTbqmFQBuCfyHKE0jLMtgN3gZUboplJPlbb/Y00cXZkyw8SOOn8+0z6s0P5qDM/vrDO8M/iv7Xloq3H1/VukY7vImJsdtN5dAMwQkfkZ+6NC6S2K0qBoQoGOanG8yTqn9Nu5hc4hWhqK9vDOXTdZYTCfFpHJYUcjKo1O1TOwtUqrmf61035YKSIz0qrrVSsyP8Y73ghAjYjQkn4P03Yt0XFqpf3QSde/6SIyPoZkuae+Q7NFZK19zAKgUYgW7mgAn/laRH2n+2i7ttWxaAwvi9AkABPVqLCY79n+AMLU7F8COELXsruRzCZgnUqWy+Dg4ODg4NCQEXL26uNG4757E0qW85DCLcDBwcHBwaEc0b9A0IKHje/bpgh64Jilg4ODg8N3AmEJoO8TkUXG9y4oYhJ1xywdHBwcHFCmKtjWCD6HXArg9ozpvNY4Zung4ODg8F3Av+EZR9oYKiLfZORnVY5ZOjg4ODg0dKnyYgAHhkiVDwT40TZPGcrTMUsHBwcHhwaLvUKuTwhwe8ka99sxSwcHBweHBolJCI+8E5W9BvB8lD8E8CqCM6FUF80ayMHBwcHBocTMsk9Irta2AVl2quBZ07YtkLLOMUsHBwcHhwaLsID625HsIyKzLCnRlhS7R9BvCaeGdXBwcHBo4AjLXvOwxSgBzw0kaUjMreJmrHLM0sHBwcGhXBGWuSco+5Wk4Gft4MXddczSwcHBwQEN0W2kPYCwnKvvBiQh34hkSaLXwgs0v41jlg4ODg4ODRVdQ6S+dwNUsD7+kID+c/CyA+3vmKWDg4ODA75j8WBD83mKyDAAz8ekPwXA7wBMj1uh/weD9ZAwoNVtPgAAAABJRU5ErkJggg=='
  };

  /* The mark is the chain's own wordmark, inlined. A chain we have no mark for
     falls back to its initial in the same box, so the list never shows a hole. */
  function chainBadge(chain, fallback) {
    var logo = CHAIN_LOGOS[chain];
    var mask = !logo && CHAIN_MASKS[chain];
    if (mask) {
      return '<span class="chain-badge is-mask" data-chain="' + esc(chain || '') +
        '" style="-webkit-mask-image:url(' + mask + ');mask-image:url(' + mask +
        ')" aria-hidden="true"></span>';
    }
    if (!logo) {
      var mark = fallback || '';
      if (!mark) return '';
      return '<span class="chain-badge is-letter" data-chain="' + esc(chain || '') +
        '" aria-hidden="true">' + esc(mark) + '</span>';
    }
    var paths = '', d = logo[1];
    for (var i = 0; i < d.length; i++) paths += '<path d="' + d[i] + '"/>';
    return '<svg class="chain-badge" data-chain="' + esc(chain || '') +
      '" viewBox="' + logo[0] + '" fill="currentColor" aria-hidden="true" ' +
      'focusable="false">' + paths + '</svg>';
  }

  function chainsFor(kind) {
    var out = [], seen = Object.create(null);
    for (var c = 0; c < S.cinemas.length; c++) {
      if (kind && cinemaKind(c) !== kind) continue;
      var chain = S.cinemas[c][1];
      if (chain && !seen[chain]) { seen[chain] = 1; out.push(chain); }
    }
    out.sort();
    return out;
  }

  function genresFor() {
    var out = [], seen = Object.create(null);
    for (var i = 0; i < S.films.length; i++) {
      var gs = S.films[i][5] || [];
      for (var j = 0; j < gs.length; j++) {
        var raw = String(gs[j] || '').trim();
        var key = raw.toLowerCase();
        if (raw && !seen[key]) { seen[key] = raw; out.push(raw); }
      }
    }
    out.sort(function (a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); });
    return out;
  }

  function rowPasses(row) {
    if (S.filters.accessible && !hasAttrs(row, ['CC', 'AD', 'Open Captions'])) return false;
    if (S.filters.genre) {
      var want = S.filters.genre.toLowerCase();
      var gs = S.films[S.rowFilm[row]][5] || [];
      var match = false;
      for (var g = 0; g < gs.length; g++) {
        if (String(gs[g] || '').trim().toLowerCase() === want) { match = true; break; }
      }
      if (!match) return false;
    }
    if (S.filters.imax) {
      var fmt = S.bundle.formats[S.rowFormat[row]] || '';
      if (!/imax/i.test(fmt)) return false;
    }
    if (S.filters.kind && cinemaKind(S.rowCinema[row]) !== S.filters.kind) return false;
    // Cinema rows are arrays: [name, chain, suburb, ...]. Reaching for .chain
    // here silently compared against undefined and hid every row.
    if (S.filters.chain && S.cinemas[S.rowCinema[row]][1] !== S.filters.chain) return false;
    if (S.filters.later && leavesTooLittleTime(row)) return false;
    if (S.filters.after && S.rowMinute[row] < S.filters.after) return false;
    if (S.filters.within) {
      var km = kmTo(S.rowCinema[row]);
      if (km == null || driveMinutes(km) > S.filters.within) return false;
    }
    return true;
  }

  // --------------------------------------------------------------- indexing
  function loadBundle() {
    var xhr = new XMLHttpRequest();
    xhr.open('GET', '/data/bundle.json', true);
    xhr.onload = function () {
      // Pages serves the SPA shell for a missing file with a 200. Parsing that
      // as JSON would fail confusingly, so check the type before the parse.
      var type = xhr.getResponseHeader('Content-Type') || '';
      if (xhr.status !== 200) {
        return fail('The server answered HTTP ' + xhr.status + ' for the data file.');
      }
      if (type.indexOf('json') < 0) {
        return fail('The data file came back as ' + type + ' instead of JSON. ' +
                    'The deploy is missing data/bundle.json.');
      }
      var bundle;
      try { bundle = JSON.parse(xhr.responseText); }
      catch (e) { return fail('The data file is not valid JSON: ' + e.message); }
      hydrate(bundle);
    };
    xhr.onerror = function () { fail('Could not reach the data file.'); };
    xhr.send();
  }

  function hydrate(bundle, skipRender) {
    index(bundle);
    if (!skipRender) {
      render();
      autoLocate();
    }
  }

  function index(bundle) {
    S.bundle = bundle;
    S.cinemas = bundle.cinemas;
    S.films = bundle.films;
    // Published aliases (aka) keyed by film key, so a programme code from a
    // listing still finds the cleaned film. Optional for older bundles.
    S.aliases = bundle.aliases || {};
    // Popularity badges, precomputed by the build (see cinemelb/buzz.py):
    // a key -> rank map for the top five and the week's openings as a list.
    S.trending = bundle.trending || {};
    S.fresh = bundle.new || [];
    S.imax = bundle.imax || [];
    S.availability = bundle.availability || { rows: [] };
    S.seating = bundle.seating || { features: [], cinemas: [] };
    if (!S.seating || !Array.isArray(S.seating.features) ||
        !Array.isArray(S.seating.cinemas)) {
      S.seating = { features: [], cinemas: [] };
    }
    S.mapCinemas = new Set();

    S.seatMaps = bundle.seat_maps || { layouts: [], sessions: {} };
    if (!S.seatMaps || !S.seatMaps.layouts || !S.seatMaps.sessions) {
      S.seatMaps = { layouts: [], sessions: {} };
    }

    // A session after midnight belongs to the previous listing day: the 00:31
    // on the 27th is the 26th's late-night session. Shift those rows onto the
    // previous date and add a day's minutes, so the day slice, the film page
    // and the time buckets all agree while the clock still reads "12:31am".
    // Rows on the first exported day are dropped — their listing day is not in
    // the build.
    var kept = [];
    var keptMaps = [];
    var raw = bundle.screenings;
    var mapSessions = S.seatMaps ? S.seatMaps.sessions : null;
    var mapLayouts = S.seatMaps ? S.seatMaps.layouts : null;
    for (var i = 0; i < raw.length; i++) {
      var r = raw[i];
      var dateIdx = r[0];
      var minute = r[2];
      if (minute < LATE_CUTOFF) {
        if (dateIdx === 0) continue;
        dateIdx -= 1;
        minute += 24 * 60;
      }
      // Seat-map keys use the bundle's original date-index and minute (before
      // the late-night shift), so look them up while r is still raw.
      var mapRef = mapSessions
        ? mapSessions[r[3] + ',' + r[1] + ',' + r[0] + ',' + r[2] + ',' + r[8]] : null;
      if (!Array.isArray(mapRef) || mapRef.length !== 2 ||
          typeof mapRef[0] !== 'number' || mapRef[0] < 0 ||
          mapRef[0] >= mapLayouts.length || typeof mapRef[1] !== 'string') {
        mapRef = null;
      }
      kept.push([dateIdx, r[1], minute, r[3], r[4], r[5], r[6], r[7], r[8], r[9] == null ? -1 : r[9]]);
      keptMaps.push(mapRef);
    }

    var n = kept.length;
    S.rowFilm = new Int32Array(n);
    S.rowCinema = new Int32Array(n);
    S.rowMinute = new Int32Array(n);
    S.rowDate = new Int32Array(n);
    S.rowFormat = new Int32Array(n);
    S.rowAttr = new Int32Array(n);
    S.rowUrl = new Int32Array(n);
    S.rowScreen = new Int32Array(n);
    S.rowSold = new Uint8Array(n);
    S.rowAvail = new Int32Array(n);
    S.rowMapLayout = new Int32Array(n);
    S.rowMapLayout.fill(-1);
    S.rowMapStatus = new Array(n);

    var byDate = new Map();
    var byFilm = new Map();
    for (var i2 = 0; i2 < n; i2++) {
      var row = kept[i2];
      S.rowDate[i2] = row[0];
      S.rowFilm[i2] = row[1];
      S.rowMinute[i2] = row[2];
      S.rowCinema[i2] = row[3];
      S.rowFormat[i2] = row[4];
      S.rowAttr[i2] = row[5];
      S.rowSold[i2] = row[6];
      S.rowUrl[i2] = row[7];
      S.rowScreen[i2] = row[8];
      S.rowAvail[i2] = row[9] == null ? -1 : row[9];
      var mapRef = keptMaps[i2];
      if (mapRef) {
        S.rowMapLayout[i2] = mapRef[0];
        S.rowMapStatus[i2] = mapRef[1];
        S.mapCinemas.add(row[3]);
      }

      var d = byDate.get(row[0]);
      if (!d) byDate.set(row[0], d = []);
      d.push(i2);

      var f = byFilm.get(row[1]);
      if (!f) byFilm.set(row[1], f = []);
      f.push(i2);
    }
    S.byDate = byDate;
    S.byFilm = byFilm;

    var now = melbourneNow();
    S.nowMinute = now.minute;
    var todayIdx = bundle.dates.indexOf(now.date);
    if (todayIdx < 0) {
      // The export can start tomorrow (or, with a stale scrape, before today).
      // Open on the first day that is not already behind us.
      todayIdx = bundle.dates.length - 1;
      for (var d0 = 0; d0 < bundle.dates.length; d0++) {
        if (bundle.dates[d0] >= now.date) { todayIdx = d0; break; }
      }
    }
    S.today = Math.max(0, todayIdx);
    renderFoot();
    renderNear();
  }

  function renderFoot() {
    var el = document.getElementById('foot-meta');
    if (!el || !S.bundle) return;
    var n = S.bundle.counts;
    var when = '';
    try {
      when = new Intl.DateTimeFormat('en-AU', {
        timeZone: TZ, day: 'numeric', month: 'short',
        hour: 'numeric', minute: '2-digit'
      }).format(new Date(S.bundle.generated));
    } catch (e) { when = ''; }
    var dot = ' <span class="dot">·</span> ';
    var last = S.bundle.dates[S.bundle.dates.length - 1];
    var availStamp = S.bundle.availability && S.bundle.availability.generated_at;
    var availWhen = availStamp ? stampText(availStamp) : '';
    el.innerHTML =
      n.screenings.toLocaleString('en-AU') + ' sessions' + dot +
      n.films + ' films' + dot +
      n.cinemas + ' cinemas' + dot +
      'through ' + esc(coverDay(last)) + dot +
      (when ? 'sessions updated ' + esc(when) : 'session time not recorded') + dot +
      (availWhen ? 'availability updated ' + esc(availWhen)
        : 'no availability snapshot in this build');

    var fr = document.getElementById('foot-ratings');
    if (fr) {
      fr.hidden = !n.rated;
      fr.innerHTML = n.rated
        ? 'Film ratings from <a href="https://www.imdb.com/" target="_blank" ' +
          'rel="noopener noreferrer">IMDb</a> (non-commercial datasets), ' +
          '<a href="https://www.rottentomatoes.com/" target="_blank" ' +
          'rel="noopener noreferrer">Rotten Tomatoes</a> and ' +
          '<a href="https://www.metacritic.com/" target="_blank" ' +
          'rel="noopener noreferrer">Metacritic</a>.'
        : '';
    }
    var fp = document.getElementById('foot-posters');
    if (fp) {
      fp.hidden = !n.posters;
      fp.textContent = n.posters
        ? 'Poster images via IMDb; remaining covers come from each venue.'
        : '';
    }
  }

  // -------------------------------------------------------------- rendering
  function pageNav(active) {
    var items = [
      ['today', '#/', 'Films', 'calendar', true],
      ['cinemas', '#/cinemas', 'Cinemas', 'film', true],
      ['offbeat', '#/offbeat', 'Offbeat', 'curtain', true],
      ['retro', '#/retro', 'Retro', 'history', true],
      ['imax', '#/imax', 'IMAX', 'screen', true],
      ['trending', '#/trending', 'Trending', 'flame', false],
      ['stats', '#/stats', 'Stats', 'bars', false]
    ];
    var html = '<nav class="page-nav" id="page-nav" aria-label="Explore">';
    for (var i = 0; i < items.length; i++) {
      var icon = uiIcon(items[i][3]).replace('class="ui-icon"', 'class="ui-icon nav-ico"');
      var labelled = items[i][4];
      html += '<a class="' + (labelled ? 'nav-label' : 'nav-icon') +
        '" href="' + items[i][1] + '" data-nav="' + items[i][0] + '"' +
        (labelled ? '' : ' aria-label="' + items[i][2] + '"') +
        (items[i][0] === active ? ' aria-current="page"' : '') + '>' +
        icon + (labelled
          ? '<span>' + items[i][2] + '</span>'
          : '<span class="sr-only">' + items[i][2] + '</span>') + '</a>';
    }
    return html + '</nav>';
  }

  function navKeyFor(route) {
    if (!route) return '';
    if (route.name === 'day' || route.name === 'film' || route.name === 'search') return 'today';
    if (route.name === 'cinema') return 'cinemas';
    if (route.name === 'cinemas' || route.name === 'offbeat' ||
        route.name === 'retro' || route.name === 'imax' ||
        route.name === 'trending' || route.name === 'stats') return route.name;
    return '';
  }

  function syncNav(route) {
    var nav = document.getElementById('page-nav');
    if (!nav) return;
    var active = navKeyFor(route);
    var links = nav.querySelectorAll('a[data-nav]');
    for (var i = 0; i < links.length; i++) {
      if (links[i].getAttribute('data-nav') === active) {
        links[i].setAttribute('aria-current', 'page');
      } else {
        links[i].removeAttribute('aria-current');
      }
    }
    var alertsBtn = document.getElementById('alerts-btn');
    if (alertsBtn) {
      if (route && route.name === 'alerts') alertsBtn.setAttribute('aria-current', 'page');
      else alertsBtn.removeAttribute('aria-current');
    }
  }

  /* Rebuilt controls (filters, view switches, sorts) replace the focused
     element. Name it before the swap so the same control gets focus back. */
  function focusKey(el) {
    if (!el || el === document.body || !el.getAttribute) return null;
    if (el.id) return '#' + el.id;
    if (el.hasAttribute('data-filter')) {
      return '[data-filter="' + el.getAttribute('data-filter') + '"]';
    }
    if (el.hasAttribute('data-clear')) return '[data-clear]';
    if (el.hasAttribute('data-view')) {
      return '[data-view="' + el.getAttribute('data-view') + '"][data-view-kind="' +
        el.getAttribute('data-view-kind') + '"]';
    }
    if (el.hasAttribute('data-layout-toggle')) return '[data-layout-toggle]';
    if (el.hasAttribute('data-near-clear')) return '[data-near-clear]';
    return null;
  }

  function restoreFocus(selector) {
    if (!selector) return;
    if (selector === '#near-q') { focusNearInput(); return; }
    var next = document.querySelector(selector);
    if (!next && selector === '[data-clear]') {
      next = document.querySelector('#filters [data-filter]');
    } else if (!next && selector === '#chain') {
      next = document.getElementById('cinema-type');
    } else if (!next && selector === '[data-near-clear]') {
      focusNearInput();
      return;
    }
    if (!next) return;
    try { next.focus({ preventScroll: true }); } catch (e) { next.focus(); }
  }

  // ------------------------------------------------------------------ alerts
  function alertKindLabel(kind) {
    for (var i = 0; i < ALERT_KINDS.length; i++) {
      if (ALERT_KINDS[i][0] === kind) return ALERT_KINDS[i][1];
    }
    return 'Keyword';
  }

  function newAlertId() {
    alertSeq += 1;
    return 'a' + Date.now().toString(36) + alertSeq.toString(36);
  }

  function saveAlerts() {
    try { localStorage.setItem(ALERTS_KEY, JSON.stringify(S.alerts)); } catch (e) { /* private mode */ }
  }

  function saveAlertSeen() {
    try { localStorage.setItem(ALERT_SEEN_KEY, JSON.stringify(S.alertSeen)); } catch (e) { /* private mode */ }
  }

  function alertDirectors() {
    var out = [], seen = Object.create(null);
    for (var i = 0; i < S.films.length; i++) {
      var ds = S.films[i][15] || [];
      for (var j = 0; j < ds.length; j++) {
        var name = String(ds[j] || '').trim();
        var key = name.toLowerCase();
        if (name && !seen[key]) { seen[key] = name; out.push(name); }
      }
    }
    out.sort(function (a, b) { return a.toLowerCase().localeCompare(b.toLowerCase()); });
    return out;
  }

  function canonicalAlertValue(kind, raw) {
    var value = String(raw == null ? '' : raw).trim();
    var lower = value.toLowerCase();
    if (kind === 'keyword' || !lower) return value;
    var candidates = kind === 'director' ? alertDirectors() : genresFor();
    var starts = [];
    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      var cl = c.toLowerCase();
      if (cl === lower) return c;
      if (cl.indexOf(lower) === 0) starts.push(c);
    }
    return starts.length === 1 ? starts[0] : value;
  }

  function alertMatches(alert) {
    var needle = String(alert && alert.value || '').trim().toLowerCase();
    if (!needle) return [];
    var out = [];
    for (var i = 0; i < S.films.length; i++) {
      var film = S.films[i];
      var hit = false;
      if (alert.kind === 'director') {
        var directors = film[15] || [];
        for (var d = 0; d < directors.length; d++) {
          if (String(directors[d] || '').toLowerCase().indexOf(needle) >= 0) { hit = true; break; }
        }
      } else if (alert.kind === 'genre') {
        var genres = film[5] || [];
        for (var g = 0; g < genres.length; g++) {
          if (String(genres[g] || '').toLowerCase().indexOf(needle) >= 0) { hit = true; break; }
        }
      } else {
        var parts = [film[1], film[2], film[5], film[7], film[15]];
        for (var p = 0; p < parts.length; p++) {
          var part = parts[p];
          if (part == null) continue;
          var text = typeof part === 'object' && part.join ? part.join(' ') : String(part);
          if (text.toLowerCase().indexOf(needle) >= 0) { hit = true; break; }
        }
      }
      if (!hit) continue;
      var info = upcomingInfo(i);
      if (info.count) out.push({ filmIdx: i, info: info });
    }
    out.sort(function (a, b) {
      var an = a.info.next, bn = b.info.next;
      var at = S.rowDate[an] * 1440 + S.rowMinute[an];
      var bt = S.rowDate[bn] * 1440 + S.rowMinute[bn];
      if (at !== bt) return at - bt;
      return String(S.films[a.filmIdx][1]).localeCompare(String(S.films[b.filmIdx][1]));
    });
    return out;
  }

  function alertNextText(info) {
    var row = info && info.next;
    if (row == null) return '';
    var iso = S.bundle.dates[S.rowDate[row]];
    var day = relative(iso) || longDay(iso);
    var cinema = S.cinemas[S.rowCinema[row]];
    return day + ' ' + clock(S.rowMinute[row]) + ' at ' + (cinema ? cinema[0] : '');
  }

  function alertNotifySupported() {
    return typeof Notification !== 'undefined';
  }

  function alertPermission() {
    if (!alertNotifySupported()) return 'unsupported';
    try { return Notification.permission || 'default'; } catch (e) { return 'unsupported'; }
  }

  function markAlertSeenFor(alert) {
    var matches = alertMatches(alert);
    for (var i = 0; i < matches.length; i++) {
      S.alertSeen[alert.id + '|' + S.films[matches[i].filmIdx][0]] = true;
    }
  }

  function notifyAlert(alert, fresh) {
    if (!alertNotifySupported()) return;
    try {
      var first = fresh[0];
      var firstFilm = S.films[first.filmIdx];
      var body;
      if (fresh.length === 1) {
        body = firstFilm[1] + ' is showing - next ' + alertNextText(first.info);
      } else {
        var names = [];
        for (var i = 0; i < fresh.length && i < 3; i++) {
          names.push(S.films[fresh[i].filmIdx][1]);
        }
        body = fresh.length + ' new films: ' + names.join(', ') +
          (fresh.length > 3 ? ', and more' : '');
      }
      var note = new Notification('cinemelb alert - ' + alertKindLabel(alert.kind) +
        ': ' + alert.value, { body: body, tag: 'cinemelb-alert-' + alert.id });
      note.onclick = function () {
        try { window.focus(); } catch (e) { /* focus blocked */ }
        location.hash = '#/film/' + encodeURIComponent(firstFilm[0]);
        if (note.close) note.close();
      };
    } catch (e) { /* notifications unavailable or blocked */ }
  }

  function updateAlertBadge() {
    if (!S.bundle) return;
    var matched = Object.create(null);
    var count = 0;
    var seenChanged = false;
    var perm = alertPermission();
    for (var a = 0; a < S.alerts.length; a++) {
      var alert = S.alerts[a];
      var prefix = alert.id + '|';
      var present = Object.create(null);
      var matches = alertMatches(alert);
      var fresh = [];
      for (var m = 0; m < matches.length; m++) {
        var key = S.films[matches[m].filmIdx][0];
        var seenKey = prefix + key;
        present[seenKey] = true;
        if (!matched[key]) { matched[key] = true; count += 1; }
        if (!S.alertSeen[seenKey]) fresh.push(matches[m]);
      }
      if (fresh.length && alert.notify && perm === 'granted') notifyAlert(alert, fresh);
      for (var sk in present) {
        if (!S.alertSeen[sk]) { S.alertSeen[sk] = true; seenChanged = true; }
      }
      for (var old in S.alertSeen) {
        if (old.indexOf(prefix) === 0 && !present[old]) {
          delete S.alertSeen[old];
          seenChanged = true;
        }
      }
    }
    if (seenChanged) saveAlertSeen();
    var badge = document.getElementById('alert-badge');
    if (badge) {
      if (count > 0) {
        badge.hidden = false;
        badge.textContent = count > 99 ? '99+' : String(count);
      } else {
        badge.hidden = true;
        badge.textContent = '';
      }
    }
    var btn = document.getElementById('alerts-btn');
    if (btn) {
      var label = 'Alerts';
      if (S.alerts.length) {
        label += ', ' + S.alerts.length + ' alert' + (S.alerts.length === 1 ? '' : 's') +
          (count ? ', ' + count + ' match' + (count === 1 ? '' : 'es') : ', no matches');
      } else {
        label += ', none set';
      }
      btn.setAttribute('aria-label', label);
      btn.setAttribute('title', 'Alerts');
    }
  }

  function renderAlertPerm() {
    var perm = alertPermission();
    var on = perm === 'granted';
    var note, action = '';
    if (on) {
      note = 'Browser notifications are on for alerts marked Notify on.';
    } else if (perm === 'denied') {
      note = 'Notifications are blocked in your browser settings for this site. Alerts still appear on the bell badge.';
    } else if (perm === 'default') {
      note = 'Alerts always appear on the bell badge. Enable browser notifications to get a notification while cinemelb is open.';
      action = '<button class="btn" id="alert-enable" type="button">Enable browser notifications</button>';
    } else {
      note = 'This browser does not support notifications. Alerts still appear on the bell badge.';
    }
    return '<section class="alert-perm' + (on ? ' is-on' : '') +
      '" id="alert-perm" tabindex="-1" aria-label="Browser notifications">' +
      '<div class="alert-perm-text"><strong class="alert-perm-title">Browser notifications</strong>' +
      '<span class="alert-perm-note">' + esc(note) + '</span></div>' + action + '</section>';
  }

  function alertOptionsHtml() {
    var html = '';
    var directors = alertDirectors();
    var genres = genresFor();
    for (var d = 0; d < directors.length; d++) {
      html += '<option value="' + esc(directors[d]) + '"></option>';
    }
    for (var g = 0; g < genres.length; g++) {
      html += '<option value="' + esc(genres[g]) + '"></option>';
    }
    return html;
  }

  function alertMatchItem(match) {
    var film = S.films[match.filmIdx];
    var meta = [];
    if (film[2]) meta.push(String(film[2]));
    meta.push('next ' + alertNextText(match.info));
    return '<li><a class="alert-match" href="#/film/' + encodeURIComponent(film[0]) + '">' +
      '<span class="alert-match-title">' + esc(film[1]) + '</span>' +
      '<span class="alert-match-meta">' + esc(meta.join(' \u00b7 ')) + '</span></a></li>';
  }

  function renderAlerts(main) {
    document.title = 'Alerts \u2014 cinemelb';
    var alerts = S.alerts;
    var matchesByAlert = [];
    var matched = Object.create(null);
    var totalMatched = 0;
    for (var a = 0; a < alerts.length; a++) {
      var matches = alertMatches(alerts[a]);
      matchesByAlert.push(matches);
      for (var m = 0; m < matches.length; m++) {
        var key = S.films[matches[m].filmIdx][0];
        if (!matched[key]) { matched[key] = true; totalMatched += 1; }
      }
    }
    var countText = alerts.length
      ? alerts.length + ' alert' + (alerts.length === 1 ? '' : 's') +
        (totalMatched ? ' \u00b7 ' + totalMatched + ' matching film' +
          (totalMatched === 1 ? '' : 's') : ' \u00b7 no matches')
      : 'No alerts';

    var html = '<div class="day-head page-head"><h1 id="alerts-title" tabindex="-1">Alerts</h1>' +
      '<span class="count">' + esc(countText) + '</span></div>' +
      '<p class="lede">Follow a director, genre, or keyword. Matches are films with ' +
      'upcoming sessions in this showtimes build; new matches light up the bell and, ' +
      'if allowed, send a browser notification while cinemelb is open.</p>' +
      renderAlertPerm() +
      '<form class="alert-form" id="alert-form" novalidate>' +
      '<div class="alert-fields">' +
      '<div class="alert-field"><label class="alert-label" for="alert-kind">Follow</label>' +
      '<select id="alert-kind" class="select">' +
      '<option value="director">Director</option>' +
      '<option value="genre">Genre</option>' +
      '<option value="keyword">Keyword</option></select></div>' +
      '<div class="alert-field alert-field-grow"><label class="alert-label" for="alert-value">' +
      'Name or word</label><input id="alert-value" class="alert-input" type="text" ' +
      'list="alert-options" placeholder="e.g. David Lynch" autocomplete="off" ' +
      'spellcheck="false" enterkeyhint="done"><datalist id="alert-options">' +
      alertOptionsHtml() + '</datalist></div>' +
      '<button class="btn alert-add" type="submit">Add alert</button>' +
      '</div>' +
      '<p class="alert-error" id="alert-error" role="alert" hidden></p>' +
      '</form>' +
      '<div class="alert-samples" role="group" aria-label="Quick alerts">' +
      '<span class="alert-samples-label">Quick add</span>' +
      '<button type="button" class="chip" data-alert-quick-kind="director" ' +
      'data-alert-quick-value="David Lynch">David Lynch</button>' +
      '<button type="button" class="chip" data-alert-quick-kind="genre" ' +
      'data-alert-quick-value="Horror">Horror</button>' +
      '<button type="button" class="chip" data-alert-quick-kind="genre" ' +
      'data-alert-quick-value="Animation">Animation</button>' +
      '</div>' +
      '<p class="sr-only" id="alert-status" role="status" aria-live="polite"></p>';

    if (!alerts.length) {
      html += '<div class="empty alert-empty"><h2>No alerts yet</h2>' +
        '<p>Add a director, genre, or keyword above to track matching films.</p></div>';
    } else {
      html += '<ul class="alert-list">';
      for (var i = 0; i < alerts.length; i++) {
        var alert = alerts[i];
        var list = matchesByAlert[i];
        var summary = list.length
          ? list.length + ' film' + (list.length === 1 ? '' : 's') +
            ' with upcoming sessions'
          : 'No matching films with upcoming sessions';
        var items = '';
        for (var j = 0; j < list.length && j < 8; j++) {
          items += alertMatchItem(list[j]);
        }
        if (list.length > 8) {
          items += '<li class="alert-more">and ' + (list.length - 8) + ' more film' +
            (list.length - 8 === 1 ? '' : 's') + '</li>';
        }
        html += '<li><article class="alert-card" data-alert-card="' + esc(alert.id) + '">' +
          '<div class="alert-card-head"><div class="alert-card-title">' +
          '<span class="alert-kind">' + esc(alertKindLabel(alert.kind)) + '</span>' +
          '<h2>' + esc(alert.value) + '</h2></div>' +
          '<div class="alert-actions">' +
          '<button type="button" class="chip' + (alert.notify ? ' is-on' : '') +
          '" data-alert-toggle="' + esc(alert.id) + '" aria-pressed="' +
          (alert.notify ? 'true' : 'false') + '">Notify ' +
          (alert.notify ? 'on' : 'off') + '</button>' +
          '<button type="button" class="chip chip-clear" data-alert-remove="' +
          esc(alert.id) + '">Remove</button></div></div>' +
          '<p class="alert-summary">' + esc(summary) + '</p>' +
          (list.length ? '<ul class="alert-matches">' + items + '</ul>' : '') +
          '</article></li>';
      }
      html += '</ul>';
    }
    main.innerHTML = html;
  }

  function showAlertError(message) {
    var el = document.getElementById('alert-error');
    if (!el) return;
    if (message) {
      el.textContent = message;
      el.hidden = false;
    } else {
      el.textContent = '';
      el.hidden = true;
    }
  }

  function announceAlert(message) {
    var el = document.getElementById('alert-status');
    if (el) el.textContent = message;
  }

  function addAlert(kind, raw) {
    if (kind !== 'director' && kind !== 'genre' && kind !== 'keyword') kind = 'director';
    var value = String(raw == null ? '' : raw).trim();
    if (!value) return { ok: false, error: 'Enter a director, genre, or word to follow.' };
    value = canonicalAlertValue(kind, value);
    var lower = value.toLowerCase();
    for (var i = 0; i < S.alerts.length; i++) {
      if (S.alerts[i].kind === kind && S.alerts[i].value.toLowerCase() === lower) {
        return { ok: false, error: 'You already follow "' + value + '" with a ' +
          alertKindLabel(kind).toLowerCase() + ' alert.' };
      }
    }
    var alert = { id: newAlertId(), kind: kind, value: value, notify: true };
    S.alerts.push(alert);
    // Current matches become the baseline; only later new matches notify.
    markAlertSeenFor(alert);
    saveAlerts();
    saveAlertSeen();
    return { ok: true, alert: alert };
  }

  function onAlertSubmit(event) {
    var form = event.target && event.target.closest ? event.target.closest('#alert-form') : null;
    if (!form) return;
    event.preventDefault();
    var kindEl = document.getElementById('alert-kind');
    var valueEl = document.getElementById('alert-value');
    var res = addAlert(kindEl ? kindEl.value : 'director', valueEl ? valueEl.value : '');
    if (!res.ok) {
      showAlertError(res.error);
      if (valueEl) valueEl.focus();
      return;
    }
    render();
    focusIfPresent('#alert-value');
    announceAlert('Alert added for ' + res.alert.value + '.');
  }

  function focusAlertControl(attr, id) {
    var main = document.getElementById('main');
    if (!main) return;
    var els = main.querySelectorAll('[' + attr + ']');
    for (var i = 0; i < els.length; i++) {
      if (els[i].getAttribute(attr) === id) {
        try { els[i].focus({ preventScroll: true }); } catch (e) { els[i].focus(); }
        return;
      }
    }
  }

  function removeAlert(id) {
    var idx = -1;
    for (var i = 0; i < S.alerts.length; i++) {
      if (S.alerts[i].id === id) { idx = i; break; }
    }
    if (idx < 0) return;
    var value = S.alerts[idx].value;
    S.alerts.splice(idx, 1);
    var prefix = id + '|';
    for (var key in S.alertSeen) {
      if (key.indexOf(prefix) === 0) delete S.alertSeen[key];
    }
    saveAlerts();
    saveAlertSeen();
    render();
    focusIfPresent(S.alerts.length ? '#alert-value' : '#alerts-title');
    announceAlert('Alert removed for ' + value + '.');
  }

  function toggleAlert(id) {
    var alert = null;
    for (var i = 0; i < S.alerts.length; i++) {
      if (S.alerts[i].id === id) { alert = S.alerts[i]; break; }
    }
    if (!alert) return;
    alert.notify = !alert.notify;
    saveAlerts();
    render();
    focusAlertControl('data-alert-toggle', id);
    announceAlert('Notifications for ' + alert.value + ' turned ' +
      (alert.notify ? 'on' : 'off') + '.');
  }

  function requestAlertPermission() {
    if (!alertNotifySupported()) return;
    var done = false;
    function finish() {
      if (done) return;
      done = true;
      render();
      focusIfPresent('#alert-perm');
      announceAlert(alertPermission() === 'granted'
        ? 'Browser notifications enabled.' : 'Browser notifications were not enabled.');
    }
    try {
      var ret = Notification.requestPermission(function () { finish(); });
      if (ret && typeof ret.then === 'function') {
        ret.then(function () { finish(); }, function () { finish(); });
      }
    } catch (e) { finish(); }
  }

  function onAlertsClick(event) {
    var target = event.target;
    if (!target || !target.closest) return;
    if (target.closest('#alert-enable')) { requestAlertPermission(); return; }
    var quick = target.closest('[data-alert-quick-kind]');
    if (quick) {
      var res = addAlert(quick.getAttribute('data-alert-quick-kind'),
        quick.getAttribute('data-alert-quick-value'));
      if (!res.ok) {
        showAlertError(res.error);
        focusIfPresent('#alert-value');
        return;
      }
      render();
      focusIfPresent('#alert-value');
      announceAlert('Alert added for ' + res.alert.value + '.');
      return;
    }
    var rm = target.closest('[data-alert-remove]');
    if (rm) { removeAlert(rm.getAttribute('data-alert-remove')); return; }
    var tog = target.closest('[data-alert-toggle]');
    if (tog) { toggleAlert(tog.getAttribute('data-alert-toggle')); return; }
  }

  function loadAlerts() {
    S.alerts = [];
    S.alertSeen = {};
    try {
      var raw = JSON.parse(localStorage.getItem(ALERTS_KEY) || '[]');
      if (Array.isArray(raw)) {
        for (var i = 0; i < raw.length; i++) {
          var a = raw[i];
          if (!a || typeof a !== 'object') continue;
          var kind = a.kind === 'genre' || a.kind === 'keyword' || a.kind === 'director'
            ? a.kind : 'director';
          var value = String(a.value == null ? '' : a.value).trim();
          if (!value) continue;
          var id = a.id ? String(a.id) : newAlertId();
          S.alerts.push({ id: id, kind: kind, value: value, notify: a.notify !== false });
        }
      }
      var seen = JSON.parse(localStorage.getItem(ALERT_SEEN_KEY) || '{}');
      if (seen && typeof seen === 'object' && !Array.isArray(seen)) S.alertSeen = seen;
    } catch (e) {
      S.alerts = [];
      S.alertSeen = {};
    }
  }

  function render() {
    var main = document.getElementById('main');
    if (!S.bundle) return;
    var focusSel = focusKey(document.activeElement);
    // A persisted travel sort outlives the place it was chosen for.
    if (!S.place && sortNeedsPlace(S.sort)) S.sort = 'soonest';
    // Route first: the rail highlights whichever day the route names, so
    // reading S.route before it is refreshed left the highlight one click behind.
    var route = parseRoute();
    S.route = route;
    var routeKey = route.name + '|' + (route.film || route.q || route.date || '') +
      (route.time ? '|' + route.time : '') + (route.history ? '|history' : '') +
      (route.cinema ? '|cinema=' + route.cinema : '') +
      (route.view ? '|view=' + route.view : '') + (route.window ? '|window=' + route.window : '');
    var changed = routeKey !== S.routeKey;
    if (changed) S.soonContext = null;
    syncSearchInput(route, changed);
    syncNav(route);
    if (changed && route.name !== 'search') closeSuggest();
    renderRail();
    renderFilters();
    // The search page is about films, not sessions; the session filters and
    // the location bar would imply they narrow the results.
    var onSearch = route.name === 'search';
    var flat = onSearch || route.name === 'cinemas' || route.name === 'cinema' ||
      route.name === 'offbeat' || route.name === 'retro' || route.name === 'imax' ||
      route.name === 'alerts' || route.name === 'trending' || route.name === 'stats';
    var filters = document.getElementById('filters');
    if (filters) filters.hidden = flat;
    var nearbar = document.getElementById('nearbar');
    if (nearbar) nearbar.hidden = flat;
    main.classList.toggle('is-near', !!S.place);
    S.cardHtml = Object.create(null);
    S.activeRouteKey = routeKey;
    var rail = document.getElementById('rail');
    if (rail) rail.hidden = route.name === 'film' || route.name === 'trending' ||
      route.name === 'stats' || route.name === 'offbeat' || route.name === 'retro' ||
      route.name === 'alerts';
    if (route.name === 'film') renderFilm(main, route.film, route.time, route.history);
    else if (route.name === 'search') renderSearch(main, route.q, route.history);
    else if (route.name === 'trending') renderTrending(main, route.view);
    else if (route.name === 'offbeat') renderOffbeat(main);
    else if (route.name === 'retro') renderRetro(main);
    else if (route.name === 'stats') renderStats(main, route.window);
    else if (route.name === 'cinemas') renderCinemas(main);
    else if (route.name === 'cinema') renderCinema(main, route.cinema, route.date);
    else if (route.name === 'imax') renderImax(main);
    else if (route.name === 'alerts') renderAlerts(main);
    else renderDay(main, route.date, route.cinema);
    updateAlertBadge();

    S.routeKey = routeKey;
    // A new route starts at the top; Back/Forward returns to the list position
    // saved on that history entry rather than inheriting the previous offset.
    if (changed && S.renderedOnce) {
      var savedY = window.history && window.history.state &&
        typeof window.history.state.scrollY === 'number' ? window.history.state.scrollY : 0;
      window.scrollTo(0, savedY);
      var heading = main.querySelector('h1');
      try {
        if (heading) {
          heading.setAttribute('tabindex', '-1');
          heading.focus({ preventScroll: true });
        } else {
          main.focus({ preventScroll: true });
        }
      } catch (e) { /* focus options unsupported */ }
    } else if (focusSel) {
      restoreFocus(focusSel);
    }
    S.renderedOnce = true;
  }

  function decodeQueryPart(value) {
    var raw = String(value || '').replace(/\+/g, ' ');
    try { return decodeURIComponent(raw); } catch (e) { return raw; }
  }

  function parseQuery(query) {
    var out = {};
    var parts = String(query || '').split('&');
    for (var i = 0; i < parts.length; i++) {
      if (!parts[i]) continue;
      var eq = parts[i].indexOf('=');
      var key = decodeQueryPart(eq < 0 ? parts[i] : parts[i].slice(0, eq));
      var value = decodeQueryPart(eq < 0 ? '' : parts[i].slice(eq + 1));
      if (key) out[key] = value;
    }
    return out;
  }

  function syncSearchInput(route, routeChanged) {
    var input = document.getElementById('q');
    if (!input) return;
    if (route.name === 'search') {
      var query = String(route.q || '');
      if (input.value !== query) input.value = query;
    } else if (routeChanged) {
      input.value = '';
    }
  }

  function venueIndexByName(name) {
    var wanted = String(name || '').trim();
    if (!wanted) return -1;
    for (var i = 0; i < S.cinemas.length; i++) {
      if (S.cinemas[i][0] === wanted) return i;
    }
    return -1;
  }

  function slugifyName(name) {
    return String(name || '').toLowerCase().replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  // Real path URLs exist for crawlers and no-JS readers (generated at export).
  // Hash routes remain the in-app navigation; a path is only read on first
  // load, when there is no hash to honour.
  function pathRoute() {
    var path = location.pathname || '/';
    var idx = path.indexOf('/index.html');
    if (idx >= 0) path = path.slice(0, idx) + '/';
    if (path === '/' || path === '') return '';
    var segs;
    try {
      segs = path.split('/').filter(Boolean).map(decodeURIComponent);
    } catch (e) { return ''; }
    if (segs[0] === 'cinemas') {
      if (segs.length === 1) return '/cinemas';
      if (segs.length === 2) {
        var counts = {};
        for (var i = 0; i < S.cinemas.length; i++) {
          var base = slugifyName(S.cinemas[i][0]) || ('cinema-' + (i + 1));
          counts[base] = (counts[base] || 0) + 1;
          var slug = counts[base] === 1 ? base : base + '-' + counts[base];
          if (slug === segs[1]) {
            return '/cinema/' + encodeURIComponent(S.cinemas[i][0]);
          }
        }
      }
      return '';
    }
    if (segs[0] === 'films') {
      if (segs.length === 1) return '/trending?view=all';
      if (segs.length === 2) return '/film/' + encodeURIComponent(segs[1]);
    }
    return '';
  }

  function parseRoute() {
    var h = location.hash.replace(/^#/, '');
    if (!h) h = pathRoute();
    if (h.indexOf('/film/') === 0) {
      var rest = h.slice(6);
      var time = '';
      var historyFlag = false;
      var qpos = rest.indexOf('?');
      if (qpos >= 0) {
        var params = rest.slice(qpos + 1).split('&');
        rest = rest.slice(0, qpos);
        for (var p = 0; p < params.length; p++) {
          var pair = params[p].split('=');
          if (pair[0] === 'time') time = decodeURIComponent(pair[1] || '');
          else if (pair[0] === 'history' && pair[1] === '1') historyFlag = true;
        }
      }
      return { name: 'film', film: decodeURIComponent(rest), time: time || null,
               history: historyFlag, date: null, q: null };
    }
    if (h === '/search' || h.indexOf('/search/') === 0 || h.indexOf('/search?') === 0) {
      var search = h.indexOf('/search/') === 0 ? h.slice(8) : '';
      var searchFlag = false;
      var spos = search.indexOf('?');
      var searchQuery = '';
      if (spos >= 0) {
        searchQuery = search.slice(spos + 1);
        search = search.slice(0, spos);
      } else if (h.indexOf('/search?') === 0) {
        searchQuery = h.slice(h.indexOf('?') + 1);
      }
      if (searchQuery) {
        var sparams = searchQuery.split('&');
        for (var sp = 0; sp < sparams.length; sp++) {
          var spair = sparams[sp].split('=');
          if (spair[0] === 'history' && spair[1] === '1') searchFlag = true;
        }
      }
      return { name: 'search', film: null, date: null,
               q: decodeURIComponent(search), history: searchFlag };
    }
    if (h.indexOf('/day/') === 0) {
      var day = h.slice(5), dayQuery = '';
      var dpos = day.indexOf('?');
      if (dpos >= 0) {
        dayQuery = day.slice(dpos + 1);
        day = day.slice(0, dpos);
      }
      var dp = parseQuery(dayQuery);
      return { name: 'day', date: day, film: null, q: null,
               cinema: dp.cinema ? dp.cinema.trim() || null : null };
    }
    if (h.indexOf('/trending') === 0) {
      var tq = h.indexOf('?') >= 0 ? parseQuery(h.slice(h.indexOf('?') + 1)) : {};
      var tv = tq.view;
      if (tv !== 'new' && tv !== 'all') tv = 'trending';
      return { name: 'trending', view: tv, film: null, date: null, q: null };
    }
    if (h.indexOf('/stats') === 0) {
      var sq = h.indexOf('?') >= 0 ? parseQuery(h.slice(h.indexOf('?') + 1)) : {};
      var sw = sq.window;
      if (sw !== '30d' && sw !== 'all') sw = '7d';
      return { name: 'stats', window: sw, film: null, date: null, q: null };
    }
    if (h.indexOf('/offbeat') === 0) {
      return { name: 'offbeat', film: null, date: null, q: null };
    }
    if (h.indexOf('/retro') === 0) {
      return { name: 'retro', film: null, date: null, q: null };
    }
    if (h.indexOf('/cinemas') === 0) {
      return { name: 'cinemas', film: null, date: null, q: null };
    }
    if (h.indexOf('/cinema/') === 0) {
      var cpath = h.slice(8);
      var cquery = cpath.indexOf('?');
      if (cquery >= 0) cpath = cpath.slice(0, cquery);
      var csegs = cpath.split('/');
      var cname = csegs[0] || '';
      try { cname = decodeURIComponent(cname); } catch (e) { /* malformed escape */ }
      var cdate = csegs[1] || '';
      try { cdate = cdate ? decodeURIComponent(cdate) : ''; } catch (e) { cdate = ''; }
      return { name: 'cinema', cinema: cname, date: cdate || null, film: null, q: null };
    }
    if (h.indexOf('/imax') === 0) {
      return { name: 'imax', film: null, date: null, q: null };
    }
    if (h === '/alerts' || h.indexOf('/alerts?') === 0 || h.indexOf('/alerts/') === 0) {
      return { name: 'alerts', film: null, date: null, q: null };
    }
    return { name: 'day', date: null, film: null, q: null };
  }

  function renderRail() {
    var rail = document.getElementById('rail');
    var dates = S.bundle.dates;
    var start = Math.max(0, S.today);
    var end = Math.min(dates.length, start + RAIL_DAYS);
    var cinemaMode = S.route.name === 'cinema';
    var current = S.route.name === 'day'
      ? S.route.date : (cinemaMode ? S.route.date : null);
    var scopedVenue = S.route.name === 'day' && current && S.route.cinema
      ? venueIndexByName(S.route.cinema) : -1;
    var scope = scopedVenue >= 0
      ? '?cinema=' + encodeURIComponent(S.cinemas[scopedVenue][0]) : '';
    var cinemaBase = cinemaMode
      ? '#/cinema/' + encodeURIComponent(S.route.cinema || '') + '/' : '';
    var html = '';

    for (var i = start; i < end; i++) {
      var iso = dates[i];
      var p = dayParts(iso);
      var rel = relative(iso);
      var active = (iso === current) || (current === null && i === S.today);
      var href = cinemaMode ? cinemaBase + iso : '#/day/' + iso + scope;
      html += '<a class="rail-day' + (active ? ' is-active' : '') +
              '" href="' + href + '"' +
              (active ? ' aria-current="date"' : '') + '>' +
              '<span class="rail-dow">' + (rel || p.dow) + '</span>' +
              '<span class="rail-num">' + p.day + '</span>' +
              '<span class="rail-mon">' + p.mon + '</span>' +
              '</a>';
    }
    rail.innerHTML = html;
    // On a deep-linked day the active pill can sit far down the rail; bring it
    // into view when the highlighted day changes, but leave a manual rail scroll
    // alone when an unrelated control (filter, sort) re-renders the page.
    var activeEl = rail.querySelector('.rail-day.is-active');
    var activeKey = (current || (dates[start] || '') + '|' + S.route.name);
    if (activeEl && S.railShown !== activeKey && rail.scrollWidth > rail.clientWidth) {
      var rr = rail.getBoundingClientRect();
      var ar = activeEl.getBoundingClientRect();
      rail.scrollLeft += (ar.left + ar.width / 2) - (rr.left + rr.width / 2);
    }
    S.railShown = activeKey;
  }

  /* Closed cards keep their rows out of the DOM until opened, so a 50-film day
     does not parse tens of thousands of hidden session nodes on first load.
     Opened cards remember their key so Back restores the open card with its
     body already filled. */
  function cardBodyAttrs(key, open, html) {
    S.cardHtml[key] = html;
    if (open) return ' data-card-open="1"';
    return ' data-lazy-card="' + esc(key) + '"';
  }

  function hydrateCardBody(details) {
    if (!details || !details.open) return;
    var body = details.querySelector('[data-lazy-card]');
    if (!body) return;
    var key = body.getAttribute('data-lazy-card');
    var html = S.cardHtml && S.cardHtml[key];
    if (typeof html !== 'string') return;
    body.innerHTML = html;
    body.removeAttribute('data-lazy-card');
  }

  function onCardToggle(event) {
    var details = event.target;
    if (!details || !details.classList) return;
    if (!details.classList.contains('film') && !details.classList.contains('film-details')) return;
    var key = details.getAttribute('data-card-key');
    if (key) {
      if (details.open) S.cardsOpen[key] = true;
      else delete S.cardsOpen[key];
    }
    if (details.open) {
      hydrateCardBody(details);
    } else if (key) {
      // Put a closed card back to its empty lazy placeholder so a page full of
      // viewed-and-closed cards does not keep their session rows in the DOM.
      var closedBody = details.querySelector('.film-body');
      if (closedBody) {
        closedBody.innerHTML = '';
        closedBody.removeAttribute('data-card-open');
        closedBody.setAttribute('data-lazy-card', key);
      }
    }
  }

  function activeFilterCount() {
    var f = S.filters;
    return (f.accessible ? 1 : 0) + (f.imax ? 1 : 0) + (f.later ? 1 : 0) +
      (f.kind ? 1 : 0) + (f.chain ? 1 : 0) + (f.genre ? 1 : 0) +
      (f.after ? 1 : 0) + (f.within ? 1 : 0);
  }

  /* Reflect the two mobile disclosure states on their buttons and panels.
     Desktop ignores them: both controls stay inline. */
  function syncControls() {
    var filters = document.getElementById('filters');
    if (filters) filters.classList.toggle('is-open', !!S.filtersOpen);
    var ft = document.getElementById('filter-toggle');
    if (ft) {
      ft.classList.toggle('is-open', !!S.filtersOpen);
      ft.setAttribute('aria-expanded', S.filtersOpen ? 'true' : 'false');
    }
    var form = document.getElementById('near-form');
    if (form) form.classList.toggle('is-closed', !S.nearOpen);
    var nt = document.getElementById('near-toggle');
    if (nt) {
      nt.classList.toggle('is-open', !!S.nearOpen);
      nt.setAttribute('aria-expanded', S.nearOpen ? 'true' : 'false');
    }
  }

  function renderFilters() {
    var box = document.getElementById('filters');
    var html = filtersActive()
      ? '<button type="button" class="chip chip-clear" data-clear>Clear</button>'
      : '';
    html += '<button type="button" class="chip chip-icon' +
      (S.filters.accessible ? ' is-on' : '') +
      '" data-filter="accessible" aria-pressed="' + S.filters.accessible +
      '" aria-label="Accessible screenings">' +
      uiIcon('wheelchair') + '</button>';

    html += '<button type="button" class="chip' +
      (S.filters.imax ? ' is-on' : '') +
      '" data-filter="imax" aria-pressed="' + S.filters.imax + '">' +
      uiIcon('screen') + '<span>IMAX</span></button>';

    // The long label explains the filter on desktop; mobile shows the short
    // one so all chips fit one row beside the tool buttons.
    html += '<button type="button" class="chip' +
      (S.filters.later ? ' is-on' : '') +
      '" data-filter="later" aria-pressed="' + S.filters.later + '">' +
      uiIcon('clock') + '<span class="chip-long">Leaves time to get there</span>' +
      '<span class="chip-short">In time</span></button>';

    var count = activeFilterCount();
    html += '<button type="button" class="filter-toggle" id="filter-toggle"' +
      ' aria-label="Filters' + (count ? ', ' + count + ' active' : '') + '"' +
      ' aria-controls="filter-selects" aria-expanded="false">' +
      uiIcon('sliders') +
      (count ? '<span class="filter-count" aria-hidden="true">' + count + '</span>' : '') +
      '</button>';

    html += '<div class="filter-selects" id="filter-selects">';

    html += '<select id="cinema-type" class="select" aria-label="Filter by cinema type">' +
      '<option value=""' + (S.filters.kind ? '' : ' selected') + '>All cinemas</option>' +
      '<option value="chain"' + (S.filters.kind === 'chain' ? ' selected' : '') +
      '>Chains</option>' +
      '<option value="indie"' + (S.filters.kind === 'indie' ? ' selected' : '') +
      '>Independent</option>' +
      '</select>';

    // The chain list narrows with the type, so "Hoyts" cannot be selected
    // while the independent half is showing and leave a permanently empty list.
    var chains = chainsFor(S.filters.kind);
    if (chains.length > 1) {
      html += '<select id="chain" class="select" aria-label="Filter by cinema chain">' +
        '<option value="">All chains</option>';
      for (var i = 0; i < chains.length; i++) {
        var c = chains[i];
        html += '<option value="' + esc(c) + '"' +
          (c === S.filters.chain ? ' selected' : '') + '>' + esc(c) + '</option>';
      }
      html += '</select>';
    }

    html += '<select id="genre" class="select" aria-label="Filter by genre">' +
      '<option value=""' + (S.filters.genre ? '' : ' selected') + '>All genres</option>';
    var genres = genresFor();
    for (var g = 0; g < genres.length; g++) {
      var genre = genres[g];
      html += '<option value="' + esc(genre) + '"' +
        (genre.toLowerCase() === S.filters.genre.toLowerCase() ? ' selected' : '') +
        '>' + esc(genre) + '</option>';
    }
    html += '</select>';

    html += '<select id="after" class="select" aria-label="Show sessions starting after">';
    for (var a = 0; a < AFTER_PRESETS.length; a++) {
      var ap = AFTER_PRESETS[a];
      html += '<option value="' + ap[0] + '"' +
        (ap[0] === S.filters.after ? ' selected' : '') + '>' + esc(ap[1]) + '</option>';
    }
    html += '</select>';

    // Distance only makes sense once there is a point to measure from.
    if (S.place) {
      html += '<select id="within" class="select" aria-label="Show sessions within a drive time">';
      for (var w = 0; w < WITHIN_PRESETS.length; w++) {
        var wp = WITHIN_PRESETS[w];
        html += '<option value="' + wp[0] + '"' +
          (wp[0] === S.filters.within ? ' selected' : '') + '>' + esc(wp[1]) + '</option>';
      }
      html += '</select>';
    }

    html += '</div>';
    box.innerHTML = html;
    syncControls();
  }

  function resetFilterScroll() {
    var box = document.getElementById('filters');
    if (box) box.scrollLeft = 0;
  }

  function filtersActive() {
    return !!(S.filters.accessible || S.filters.imax || S.filters.kind ||
      S.filters.chain || S.filters.genre || S.filters.later || S.filters.after ||
      S.filters.within);
  }

  /* The "group by" control. It is rendered into the results, not the filter
     bar, because it changes the shape of the list rather than its contents.
     On a day, a sort control sits beside it: "Top rated" is only useful if it
     is visible without expanding a card. */
  function viewBar(kind) {
    var options = kind === 'film'
      ? [['day', 'Days'], ['cinema', 'Cinemas'], ['time', 'Times']]
      : [['film', 'Films'], ['cinema', 'Cinemas'], ['time', 'Times']];
    var current = kind === 'film' ? S.filmGroup : S.group;
    var html = '<div class="view-bar" role="group" aria-label="Group sessions">';
    for (var i = 0; i < options.length; i++) {
      var on = options[i][0] === current;
      html += '<button type="button" class="seg-btn' + (on ? ' is-on' : '') +
        '" data-view="' + options[i][0] + '" data-view-kind="' + kind +
        '" aria-pressed="' + on + '">' + esc(options[i][1]) + '</button>';
    }
    html += '</div>';
    if (kind === 'day') {
      html = '<div class="view-row">' + html + sortSelect() +
        (S.group === 'film' ? layoutToggle() : '') + '</div>';
    } else if (kind === 'film') {
      // Venue order is its own axis on a film page: soonest is the default,
      // and the travel/distance modes appear once there is a place to use.
      html = '<div class="view-row">' + html + filmSortSelect() + '</div>';
    }
    return html;
  }

  function filmSortSelect() {
    var mode = S.filmSort;
    if (sortNeedsPlace(mode) && !S.place) mode = 'soonest';
    var html = '<label class="sort-wrap"><span class="sort-label">Sort</span>' +
      '<select id="film-sort" class="select select-sort" aria-label="Sort venues">';
    for (var i = 0; i < FILM_SORTS.length; i++) {
      var value = FILM_SORTS[i][0];
      if (sortNeedsPlace(value) && !S.place) continue;
      html += '<option value="' + value + '"' +
        (value === mode ? ' selected' : '') + '>' + esc(FILM_SORTS[i][1]) + '</option>';
    }
    return html + '</select></label>';
  }

  function layoutToggle() {
    var grid = S.layout === 'grid';
    var label = grid ? 'Switch to list view' : 'Switch to poster grid';
    // Show the action, not the current state: a grid icon means "go to grid".
    var icon = grid
      ? '<path d="M4 5h12M4 10h12M4 15h12" fill="none" stroke="currentColor"' +
        ' stroke-width="1.8" stroke-linecap="round"/>'
      : '<rect x="3.5" y="4" width="5.5" height="5.5" rx="1" fill="none"' +
        ' stroke="currentColor" stroke-width="1.6"/>' +
        '<rect x="11" y="4" width="5.5" height="5.5" rx="1" fill="none"' +
        ' stroke="currentColor" stroke-width="1.6"/>' +
        '<rect x="3.5" y="11" width="5.5" height="5.5" rx="1" fill="none"' +
        ' stroke="currentColor" stroke-width="1.6"/>' +
        '<rect x="11" y="11" width="5.5" height="5.5" rx="1" fill="none"' +
        ' stroke="currentColor" stroke-width="1.6"/>';
    return '<button type="button" class="layout-btn' + (grid ? ' is-on' : '') +
      '" data-layout-toggle aria-pressed="' + grid + '" title="' + label +
      '" aria-label="' + label + '">' +
      '<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">' +
      icon + '</svg></button>';
  }

  function searchSortSelect() {
    var html = '<label class="sort-wrap"><span class="sort-label">Sort</span>' +
      '<select id="search-sort" class="select select-sort" aria-label="Sort search results">';
    for (var i = 0; i < SEARCH_SORTS.length; i++) {
      html += '<option value="' + SEARCH_SORTS[i][0] + '"' +
        (SEARCH_SORTS[i][0] === S.searchSort ? ' selected' : '') + '>' +
        esc(SEARCH_SORTS[i][1]) + '</option>';
    }
    return html + '</select></label>';
  }

  function sortSelect() {
    var html = '<label class="sort-wrap"><span class="sort-label">Sort</span>' +
      '<select id="sort" class="select select-sort" aria-label="Sort films">';
    for (var i = 0; i < SORTS.length; i++) {
      var value = SORTS[i][0];
      // The travel sorts and "Nearest" all need a point to measure from.
      if (sortNeedsPlace(value) && !S.place) continue;
      html += '<option value="' + value + '"' +
        (value === S.sort ? ' selected' : '') + '>' + esc(SORTS[i][1]) + '</option>';
    }
    return html + '</select></label>';
  }

  function renderDay(main, dayIso, cinemaName) {
    var dates = S.bundle.dates;
    if (!dayIso) dayIso = dates[S.today];
    var dateIdx = dates.indexOf(dayIso);
    if (dateIdx < 0) {
      main.innerHTML = '<div class="empty"><h1>No screenings on that day</h1>' +
        '<p>This build covers ' + esc(shortDay(dates[0])) + ' to ' +
        esc(shortDay(dates[dates.length - 1])) + '.</p></div>';
      document.title = 'No screenings on that day — cinemelb';
      return;
    }

    var wantedVenue = String(cinemaName || '').trim();
    var dayHref = '#/day/' + encodeURIComponent(dayIso);
    var venueIdx = wantedVenue ? venueIndexByName(wantedVenue) : -1;
    if (wantedVenue && venueIdx < 0) {
      main.innerHTML = '<div class="empty"><h1>Cinema not found</h1>' +
        '<p>No cinema called \u201c' + esc(wantedVenue) + '\u201d in this build. ' +
        '<a href="#/cinemas">Back to cinemas</a> or ' +
        '<a href="' + dayHref + '">view every cinema on this day</a>.</p></div>';
      document.title = 'Cinema not found — cinemelb';
      return;
    }

    var venue = venueIdx >= 0 ? S.cinemas[venueIdx] : null;
    var scopeLabel = venue ? venue[0] : '';
    var all = S.byDate.get(dateIdx) || [];
    var scoped = [];
    for (var s = 0; s < all.length; s++) {
      if (venueIdx < 0 || S.rowCinema[all[s]] === venueIdx) scoped.push(all[s]);
    }
    var rows = [];
    var films = new Set();
    for (var i = 0; i < scoped.length; i++) {
      var row = scoped[i];
      if (!rowPasses(row)) continue;
      if (isPast(row)) continue;
      rows.push(row);
      films.add(S.rowFilm[row]);
    }

    var rel = relative(dayIso);
    var head = '<div class="day-head">' +
      '<h1>' + esc(longDay(dayIso)) + '</h1>' +
      (rel ? '<span class="badge">' + esc(rel) + '</span>' : '') +
      '<span class="count" aria-live="polite">' + films.size + ' film' + (films.size === 1 ? '' : 's') +
      '<span class="count-sessions"> · ' + rows.length + ' session' +
      (rows.length === 1 ? '' : 's') + '</span></span>' + viewBar('day') + '</div>';
    var scopeLine = scopeLabel
      ? '<p class="day-scope">Sessions at <strong>' + venueLinkHtml(venue) + '</strong> · ' +
        '<a href="' + dayHref + '">All cinemas</a></p>'
      : '';

    if (!rows.length) {
      // "Nothing left" and "nothing matched your filters" are different facts,
      // and telling a user their day is over when a chip hid everything is a lie.
      var upcoming = 0;
      for (var u = 0; u < scoped.length; u++) if (!isPast(scoped[u])) upcoming++;
      var body;
      if (!scoped.length) {
        if (scopeLabel) {
          body = '<h2>No screenings at ' + esc(scopeLabel) + ' on ' + esc(shortDay(dayIso)) + '</h2>' +
            '<p>No sessions listed for this cinema on that day. ' +
            '<a href="' + dayHref + '">See all cinemas on ' + esc(shortDay(dayIso)) + '</a>.</p>';
        } else {
          body = '<h2>No screenings on that day</h2>' +
            '<p>This build covers ' + esc(shortDay(dates[0])) + ' to ' +
            esc(shortDay(dates[dates.length - 1])) + '.</p>';
        }
      } else if (!upcoming) {
        body = '<h2>' + (scopeLabel ? 'Nothing left at ' + esc(scopeLabel) : 'Nothing left today') + '</h2>' +
          '<p>Every remaining session has already started. Try tomorrow.</p>';
      } else {
        body = '<h2>No sessions match those filters</h2>' +
          '<p>' + upcoming + ' session' + (upcoming === 1 ? '' : 's') + ' on ' +
          esc(shortDay(dayIso)) + (scopeLabel ? ' at ' + esc(scopeLabel) : '') +
          ' hidden by the current filters. ' +
          '<button type="button" class="btn" data-clear>Clear filters</button></p>';
      }
      main.innerHTML = head + scopeLine + '<div class="empty">' + body + '</div>';
      document.title = shortDay(dayIso) + (scopeLabel ? ' at ' + scopeLabel : '') + ' — cinemelb';
      return;
    }

    S.soonContext = { rows: rows, isToday: dateIdx === S.today };
    var html = head + scopeLine + startingSoon(rows, dateIdx === S.today);
    if (S.group === 'cinema') html += dayByCinema(rows);
    else if (S.group === 'time') html += dayByTime(rows);
    else if (S.layout === 'grid') html += dayByFilmGrid(rows);
    else html += dayByFilm(rows);
    main.innerHTML = html;
    document.title = shortDay(dayIso) + (scopeLabel ? ' at ' + scopeLabel : '') + ' — cinemelb';
  }

  function cinemaSnapshot() {
    var next = new Map(), when = new Map(), counts = new Map(), c, i;
    for (i = 0; i < S.rowFilm.length; i++) {
      if (isPast(i)) continue;
      c = S.rowCinema[i];
      counts.set(c, (counts.get(c) || 0) + 1);
      var k = S.rowDate[i] * 1440 + S.rowMinute[i];
      if (!(when.get(c) <= k)) { when.set(c, k); next.set(c, i); }
    }
    return { next: next, counts: counts };
  }

  /* The full search page: every film match as a poster tile and every cinema
     match as a venue row, not just the six quick hits in the header dropdown.
     Relevance is the default film order; the sort applies to the film set. */
  function renderSearch(main, query, includeHistory) {
    var q = String(query || '').trim();
    var lower = q.toLowerCase();
    var input = document.getElementById('q');
    if (input && input.value.trim().toLowerCase() !== lower) input.value = q;

    if (!lower) {
      main.innerHTML = '<div class="empty"><h2>Search films or cinemas</h2>' +
        '<p>Type a film title or cinema name in the search box above, or ' +
        '<a href="#/">browse today</a>.</p></div>';
      document.title = 'Search — cinemelb';
      return;
    }

    var results = searchMatches(lower, 2000, includeHistory);
    var allMatches = includeHistory ? results : searchMatches(lower, 2000, true);
    var cinemas = searchCinemaMatches(lower, 2000);
    var hiddenPast = 0;
    if (!includeHistory) {
      for (var h = 0; h < allMatches.length; h++) {
        if (!filmHasUpcoming(allMatches[h].i) && filmHasPast(allMatches[h].i)) hiddenPast++;
      }
    }
    var toggle = '<button type="button" class="chip" data-search-history ' +
      'aria-pressed="' + (includeHistory ? 'true' : 'false') + '">' +
      'Include past screenings</button>';
    var count = results.length + ' film' + (results.length === 1 ? '' : 's');
    if (cinemas.length) {
      count += ' \u00b7 ' + cinemas.length + ' cinema' +
        (cinemas.length === 1 ? '' : 's');
    }
    if (includeHistory) count += ' \u00b7 including past screenings';
    var head = '<div class="day-head search-head">' +
      '<h1>Results for \u201c' + esc(q) + '\u201d</h1>' +
      '<span class="count" aria-live="polite">' + count + '</span>' +
      '<div class="view-row">' + toggle +
      (results.length ? searchSortSelect() : '') + '</div>' +
      '</div>';

    if (!results.length && !cinemas.length) {
      var empty;
      if (!includeHistory && hiddenPast) {
        empty = '<h2>No upcoming screenings match \u201c' + esc(q) + '\u201d</h2>' +
          '<p>' + hiddenPast + ' film' + (hiddenPast === 1 ? '' : 's') +
          ' match the title only in past screenings. Use ' +
          '\u201cInclude past screenings\u201d above to see ' +
          (hiddenPast === 1 ? 'it' : 'them') + ', or ' +
          '<a href="#/">browse what is on today</a>.</p>';
      } else {
        empty = '<h2>No films or cinemas match \u201c' + esc(q) + '\u201d</h2>' +
          '<p>Try a shorter title or cinema name, or ' +
          '<a href="#/">browse what is on today</a>.</p>';
      }
      main.innerHTML = head + '<div class="empty">' + empty + '</div>';
      document.title = 'Search: ' + q + ' — cinemelb';
      return;
    }

    var html = head;
    if (cinemas.length) {
      var snap = cinemaSnapshot();
      html += '<section class="cine-group search-cinemas" ' +
        'aria-labelledby="search-cinemas-head">' +
        '<h2 class="cine-group-head" id="search-cinemas-head">Cinemas' +
        '<span class="cine-group-count">' + cinemas.length + '</span></h2>' +
        '<ul class="cine-list">';
      for (var ci = 0; ci < cinemas.length; ci++) {
        var cinemaIdx = cinemas[ci].i;
        html += cinemaRow(cinemaIdx, snap.next.get(cinemaIdx),
          snap.counts.get(cinemaIdx) || 0);
      }
      html += '</ul></section>';
    }
    if (results.length) {
      var list = results.slice();
      if (S.searchSort === 'rating') {
        list.sort(function (a, b) {
          var ra = filmRating(S.films[a.i]);
          var rb = filmRating(S.films[b.i]);
          if (ra === null) ra = -1;
          if (rb === null) rb = -1;
          return rb - ra || a.title.localeCompare(b.title);
        });
      } else if (S.searchSort === 'title') {
        list.sort(function (a, b) { return a.title.localeCompare(b.title); });
      }
      html += '<div class="poster-grid">';
      for (var i = 0; i < list.length; i++) {
        var idx = list[i].i;
        html += filmTile(idx, S.byFilm.get(idx) || [], false, includeHistory);
      }
      html += '</div>';
    }
    main.innerHTML = html;
    document.title = 'Search: ' + q + ' — cinemelb';
  }

  /* The venue index answers "what is in this build", not "what is on": one
     card per room, grouped by chain, with only its next session. */
  function cinemaFilmsHtml(rows) {
    var byFilm = groupByFilm(rows), order = orderFilms(byFilm);
    var html = '<div class="films cinema-films">';
    for (var k = 0; k < order.length; k++) {
      var film = S.films[order[k]];
      var times = byFilm.get(order[k]).slice().sort(function (a, b) {
        return S.rowMinute[a] - S.rowMinute[b];
      });
      var meta = [];
      if (film[3]) meta.push(film[3]);
      if (film[4]) meta.push(film[4] + ' min');
      if (film[5] && film[5].length) meta.push(film[5].join(', '));
      var soonCount = 0;
      for (var q = 0; q < times.length; q++) if (isSoonShowing(times[q])) soonCount++;
      var filmHref = '#/film/' + encodeURIComponent(film[0]);
      html += '<article class="cinema-film">' +
        '<div class="cinema-film-head"><a class="cinema-film-poster" href="' +
        filmHref + '" tabindex="-1" aria-hidden="true">' +
        posterTile(film, '') + '</a>' +
        '<div class="cinema-film-main"><div class="cinema-film-title-row"><h3 class="cinema-film-title">' +
        '<a href="' + filmHref + '">' + esc(film[1]) + '</a></h3>' +
        filmBadges(film) + '</div>' +
        metaLine(film, meta.join(' \u00b7 '), null) +
        '<p class="cinema-film-count">' + times.length + ' session' +
        (times.length === 1 ? '' : 's') + ' on this day' +
        (soonCount ? ' \u00b7 ' + soonCount + ' starting soon' : '') + '</p>' +
        '</div></div>' +
        '<div class="sessions">' + sessions(times) + '</div>' +
        '</article>';
    }
    return html + '</div>';
  }

  /* A venue's own page: its details, then the films it screens on one day.
     Sessions ignore the day-page filters and the past cutoff keeps only what
     is still catchable, matching a cinema-scoped day page. */
  function renderCinema(main, name, dayIso) {
    var dates = S.bundle.dates;
    var wanted = String(name || '').trim();
    var venueIdx = venueIndexByName(wanted);
    if (venueIdx < 0) {
      main.innerHTML = '<div class="empty"><h1>Cinema not found</h1>' +
        '<p>' + (wanted ? 'No cinema called \u201c' + esc(wanted) + '\u201d'
          : 'No cinema was named') + ' in this build. ' +
        '<a href="#/cinemas">Back to cinemas</a>.</p></div>';
      document.title = 'Cinema not found — cinemelb';
      return;
    }
    var c = S.cinemas[venueIdx];
    var base = '#/cinema/' + encodeURIComponent(c[0]);
    var picked = String(dayIso || '').trim();
    var dateIdx = picked ? dates.indexOf(picked) : S.today;
    if (dateIdx < 0) {
      main.innerHTML = '<div class="empty"><h1>No screenings on that day</h1>' +
        '<p>This build covers ' + esc(shortDay(dates[0])) + ' to ' +
        esc(shortDay(dates[dates.length - 1])) + '. ' +
        '<a href="' + base + '">Show ' + esc(c[0]) + ' today</a>.</p></div>';
      document.title = 'No screenings on that day — cinemelb';
      return;
    }
    var iso = dates[dateIdx];
    var all = S.byDate.get(dateIdx) || [];
    var scoped = [];
    for (var i = 0; i < all.length; i++) {
      if (S.rowCinema[all[i]] === venueIdx) scoped.push(all[i]);
    }
    var rows = [];
    for (var j = 0; j < scoped.length; j++) {
      if (!isPast(scoped[j])) rows.push(scoped[j]);
    }
    var byFilm = groupByFilm(rows);

    var tags = c[5] || [], tagHtml = '';
    for (var t = 0; t < tags.length && t < 4; t++) {
      if (tags[t] !== 'independent') {
        tagHtml += '<span class="tag">' + esc(tags[t]) + '</span>';
      }
    }
    var badge = c[1] ? chainBadge(c[1], '') : '';
    var nearKm = S.place ? kmTo(venueIdx) : null;
    var html = '<div class="cinema-hero">' +
      '<a class="cinema-back" href="#/cinemas">All cinemas</a>' +
      '<div class="cinema-title-row"><h1>' + venueNameHtml(c) + '</h1>' +
      (badge ? '<span class="cinema-chain">' + badge + '</span>' : '') + '</div>' +
      (c[3] || c[2] || venueActions(venueIdx)
        ? '<div class="venue-meta">' +
          (c[3] ? '<span class="venue-addr">' + esc(c[3]) + '</span>' : '') +
          (c[2] && !suburbInName(c) ? '<span class="venue-sub">' + esc(c[2]) + '</span>' : '') +
          venueActions(venueIdx) + '</div>'
        : '') +
      (nearKm != null
        ? '<p class="cinema-near mrest">' + esc(fmtKm(nearKm)) + ' away \u00b7 ' +
          travelBits(nearKm, venueIdx) + '</p>'
        : '') +
      (tagHtml ? '<div class="cine-tags">' + tagHtml + '</div>' : '') +
      venueSeating(venueIdx) +
      '</div>';

    var rel = relative(iso);
    html += '<section class="cinema-day" aria-labelledby="cinema-day-head">' +
      '<div class="day-head cinema-day-head">' +
      '<h2 id="cinema-day-head">' + esc(longDay(iso)) + '</h2>' +
      (rel ? '<span class="badge">' + esc(rel) + '</span>' : '') +
      '<span class="count" aria-live="polite">' + byFilm.size + ' film' +
      (byFilm.size === 1 ? '' : 's') +
      '<span class="count-sessions"> \u00b7 ' + rows.length + ' session' +
      (rows.length === 1 ? '' : 's') + '</span></span></div>';

    if (!rows.length && dateIdx === S.today && !scoped.length) {
      var upcoming = [];
      for (var d = dateIdx + 1; d < dates.length; d++) {
        var laterAll = S.byDate.get(d) || [], later = [];
        for (var z = 0; z < laterAll.length; z++) {
          if (S.rowCinema[laterAll[z]] === venueIdx && !isPast(laterAll[z])) later.push(laterAll[z]);
        }
        if (later.length) upcoming.push([dates[d], later]);
      }
      var upcomingCount = 0;
      for (var u = 0; u < upcoming.length; u++) upcomingCount += upcoming[u][1].length;
      html += '<div class="empty cinema-empty-today"><h2>Nothing showing today</h2>' +
        '<p>No screenings at ' + esc(c[0]) + ' today.' +
        (upcomingCount ? ' Upcoming showings are listed below.'
          : ' No upcoming showings are listed in this build.') + '</p></div>';
      if (upcomingCount) {
        html += '<section class="cinema-upcoming" aria-labelledby="cinema-upcoming-head">' +
          '<div class="day-head cinema-day-head"><h2 id="cinema-upcoming-head">Upcoming showings</h2>' +
          '<span class="badge">' + upcomingCount + ' session' +
          (upcomingCount === 1 ? '' : 's') + '</span></div>';
        for (var u2 = 0; u2 < upcoming.length; u2++) {
          html += '<section class="cinema-upcoming-day" data-date="' + esc(upcoming[u2][0]) + '">' +
            '<h3 class="cinema-upcoming-date"><a href="' + base + '/' +
            upcoming[u2][0] + '">' + esc(coverDay(upcoming[u2][0])) + '</a></h3>' +
            cinemaFilmsHtml(upcoming[u2][1]) + '</section>';
        }
        html += '</section>';
      }
      html += '</section>';
    } else if (!rows.length) {
      var otherDay = dateIdx === S.today
        ? (dateIdx + 1 < dates.length
          ? '<a href="' + base + '/' + dates[dateIdx + 1] + '">See ' +
            esc(c[0]) + ' on ' + esc(shortDay(dates[dateIdx + 1])) + '</a>'
          : '')
        : '<a href="' + base + '">See ' + esc(c[0]) + ' today</a>';
      var message = !scoped.length
        ? '<h2>No screenings at ' + esc(c[0]) + ' on ' + esc(shortDay(iso)) + '</h2>' +
          '<p>No sessions are listed for this cinema on that day.</p>'
        : '<h2>Nothing left at ' + esc(c[0]) + '</h2>' +
          '<p>Every session at this cinema on ' + esc(shortDay(iso)) +
          ' has already started.</p>';
      html += '<div class="empty">' + message +
        '<p>' + (otherDay ||
          '<a href="#/day/' + iso + '?cinema=' + encodeURIComponent(c[0]) +
          '">See every cinema on ' + esc(shortDay(iso)) + '</a>') + '</p></div>';
    } else {
      S.soonContext = { rows: rows, isToday: dateIdx === S.today };
      html += startingSoon(rows, dateIdx === S.today) + cinemaFilmsHtml(rows) + '</section>';
    }
    main.innerHTML = html;
    document.title = shortDay(iso) + ' at ' + c[0] + ' — cinemelb';
  }

  function renderCinemas(main) {
    var snap = cinemaSnapshot(), next = snap.next, counts = snap.counts, c, i;
    var groups = {}, rank = ['Village', 'Hoyts', 'Palace', 'Reading',
      'IMAX', 'Acmi', 'Metro', 'United'];
    for (i = 0; i < S.cinemas.length; i++) {
      var name = S.cinemas[i][1] || 'Independent';
      (groups[name] = groups[name] || []).push(i);
    }
    var html = '<div class="day-head"><h1>Cinemas</h1>' +
      '<span class="badge">' + S.cinemas.length + ' venues</span>' +
      '<span class="count">' + S.rowFilm.length.toLocaleString('en-AU') +
      ' sessions, through ' +
      esc(coverDay(S.bundle.dates[S.bundle.dates.length - 1])) + '</span></div>' +
      '<p class="lede">Every venue in this build, with directions, contact ' +
      'details and the next session it is selling.</p>';
    var order = Object.keys(groups).sort(function (a, b) {
      var ra = a === 'Independent' ? 99 : rank.indexOf(a),
          rb = b === 'Independent' ? 99 : rank.indexOf(b);
      return (ra < 0 ? 50 : ra) - (rb < 0 ? 50 : rb) || a.localeCompare(b);
    });
    for (var g = 0; g < order.length; g++) {
      name = order[g];
      var venues = groups[name].sort(function (x, y) {
        return S.cinemas[x][0].localeCompare(S.cinemas[y][0]);
      });
      var slug = name.toLowerCase().replace(/[^a-z0-9]+/g, '-');
      var badge = chainBadge(name);
      /* The wordmark is the heading when we have one; the name still has to be
         readable to a screen reader, so it stays as visually hidden text. */
      var label = badge ? '<span class="sr-only">' + esc(name) + '</span>' : esc(name);
      html += '<section class="cine-group" aria-labelledby="cg-' + slug + '">' +
        '<h2 class="cine-group-head" id="cg-' + slug + '">' +
        badge + label +
        '<span class="cine-group-count">' + venues.length + ' venue' +
        (venues.length === 1 ? '' : 's') + '</span></h2><ul class="cine-list">';
      for (var v = 0; v < venues.length; v++) {
        html += cinemaRow(venues[v], next.get(venues[v]), counts.get(venues[v]));
      }
      html += '</ul></section>';
    }
    main.innerHTML = html;
    document.title = 'Cinemas — cinemelb';
  }

  function imaxOrUnknown(value) {
    return value === true ? 'Yes' : value === false ? 'No' : 'Not confirmed';
  }

  function imaxCard(v, largest) {
    var w = v.screen_width_m, h = v.screen_height_m;
    var size = w != null
      ? (h != null ? w + ' \u00d7 ' + h + ' m' : w + ' m wide')
      : 'Not published';
    var seats = v.seats != null ? Number(v.seats).toLocaleString('en-AU') : 'Not published';
    var tags = '';
    if (v.film_70mm) tags += '<span class="tag imax-tag">True IMAX \u00b7 15/70 film</span>';
    else if (v.laser) tags += '<span class="tag imax-tag">IMAX with Laser</span>';
    else tags += '<span class="tag imax-tag">Digital IMAX</span>';
    if (largest) tags += '<span class="tag imax-tag is-best">Largest screen</span>';
    var confidence = { official: 'Official details', reported: 'Reported details',
                       announced: 'Announced details' }[v.confidence] || 'Curated details';
    tags += '<span class="tag">' + esc(confidence) + '</span>';
    var sources = '';
    for (var i = 0; i < (v.sources || []).length; i++) {
      var s = v.sources[i];
      if (!safeHref(s && s.url)) continue;
      sources += (sources ? ' \u00b7 ' : '') + '<a href="' + esc(safeHref(s.url)) +
        '" target="_blank" rel="noopener noreferrer">' + esc(s.label || 'Source') + '</a>';
    }
    var rows = [
      ['Screen', size],
      ['Seats', seats],
      ['Projection', v.projection || 'Not published'],
      ['70mm film', imaxOrUnknown(v.film_70mm)],
      ['Laser', imaxOrUnknown(v.laser)],
      ['Sound', v.sound || 'Not published'],
      ['Seating', v.seating || 'Not published']
    ];
    var dl = '';
    for (var j = 0; j < rows.length; j++) {
      dl += '<div><dt>' + esc(rows[j][0]) + '</dt><dd>' + esc(rows[j][1]) + '</dd></div>';
    }
    var imaxIdx = venueIndexByName(v.venue);
    if (imaxIdx < 0) {
      var plain = String(v.venue || '').replace(/\s+IMAX$/i, '').trim();
      if (plain && plain !== String(v.venue || '').trim()) imaxIdx = venueIndexByName(plain);
    }
    return '<article class="imax-card">' +
      '<div class="imax-card-head"><h2>' +
      (imaxIdx >= 0 ? venueLinkHtml(S.cinemas[imaxIdx]) : esc(v.venue)) +
      '</h2>' +
      (chainBadge(v.chain) || '') + '</div>' +
      '<p class="imax-meta">' + esc(v.suburb) + (v.opened ? ' \u00b7 opened ' + esc(v.opened) : '') + '</p>' +
      '<div class="imax-tags">' + tags + '</div>' +
      '<dl class="imax-specs">' + dl + '</dl>' +
      (v.notes ? '<p class="imax-notes">' + esc(v.notes) + '</p>' : '') +
      (sources ? '<p class="imax-sources">Sources: ' + sources + '</p>' : '') +
      '</article>';
  }

  function renderImax(main) {
    var venues = (S.imax || []).slice();
    venues.sort(function (a, b) {
      var aw = a.screen_width_m == null ? -1 : a.screen_width_m;
      var bw = b.screen_width_m == null ? -1 : b.screen_width_m;
      return (bw - aw) || String(a.venue || '').localeCompare(String(b.venue || ''));
    });
    var html = '<div class="day-head"><h1>IMAX in Melbourne</h1>' +
      '<span class="badge">' + venues.length + ' venue' + (venues.length === 1 ? '' : 's') + '</span>' +
      '<button type="button" class="chip" data-filter="imax-go">Show IMAX sessions</button></div>' +
      '<p class="lede">Screen specifications for every IMAX venue in Melbourne. ' +
      '&ldquo;True IMAX&rdquo; means a 15/70 film projector and the large-format screen; ' +
      'Chadstone, Melbourne Central and Fountain Gate are newer IMAX with Laser sites. ' +
      'Fields venues do not publish are marked &ldquo;Not published&rdquo; rather than estimated.</p>';
    if (!venues.length) {
      html += '<div class="empty"><h2>No IMAX data in this build</h2>' +
        '<p>The venue guide was not included when this bundle was exported.</p></div>';
    } else {
      html += '<div class="imax-grid">';
      for (var i = 0; i < venues.length; i++) {
        html += imaxCard(venues[i], i === 0 && venues[i].screen_width_m != null);
      }
      html += '</div>';
    }
    main.innerHTML = html;
    document.title = 'IMAX in Melbourne — cinemelb';
  }

  /* Under the IMAX filter, the widest-screen IMAX venue leads every venue
     ordering (and collapsed film venue summary) so the flagship screen is
     first, while the remaining venues keep their normal order. */
  function imaxLeadCinema() {
    if (!S.filters || !S.filters.imax || !S.imax || !S.imax.length) return -1;
    var best = null;
    for (var i = 0; i < S.imax.length; i++) {
      var w = S.imax[i].screen_width_m;
      if (typeof w !== 'number' || w <= 0) continue;
      if (!best || w > best.screen_width_m) best = S.imax[i];
    }
    if (!best) return -1;
    for (var c = 0; c < S.cinemas.length; c++) {
      if (S.cinemas[c][0] === best.venue) return c;
    }
    return -1;
  }

  function leadFirst(lead, a, b) {
    if (lead < 0) return 0;
    return (a === lead ? 0 : 1) - (b === lead ? 0 : 1);
  }

  function filmIndexByKey(key) {
    for (var i = 0; i < S.films.length; i++) {
      if (S.films[i][0] === key) return i;
    }
    return -1;
  }

  function upcomingInfo(filmIdx) {
    var rows = S.byFilm.get(filmIdx) || [];
    var future = [];
    for (var i = 0; i < rows.length; i++) {
      if (!isPast(rows[i])) future.push(rows[i]);
    }
    future.sort(function (a, b) {
      return S.rowDate[a] - S.rowDate[b] || S.rowMinute[a] - S.rowMinute[b];
    });
    return { rows: future, count: future.length, next: future.length ? future[0] : null };
  }

  function trendCard(filmIdx, position) {
    var film = S.films[filmIdx];
    var info = upcomingInfo(filmIdx);
    var meta = info.count + ' upcoming session' + (info.count === 1 ? '' : 's');
    if (info.next != null) {
      var iso = S.bundle.dates[S.rowDate[info.next]];
      var rel = relative(iso);
      meta += ' \u00b7 next ' + (rel ? rel + ' ' : '') + clock(S.rowMinute[info.next]);
    }
    var rank = typeof position === 'number'
      ? '<span class="trend-rank">' + uiIcon(position < 3 ? 'flame' : 'trendUp') +
        '#' + (position + 1) + '</span>' : '';
    return '<li class="trend-item">' +
      '<a class="trend-card" href="#/film/' + encodeURIComponent(film[0]) + '">' +
      posterTile(film, 'trend-thumb') +
      '<div class="trend-body">' + rank +
        '<h2 class="trend-title">' + esc(film[1]) + '</h2>' +
        filmBadges(film) +
        '<span class="trend-meta">' + esc(meta) + '</span>' +
      '</div></a></li>';
  }

  function renderTrending(main, view) {
    var active = view === 'new' || view === 'all' ? view : 'trending';
    var list = [], i;
    if (active === 'new') {
      var seen = Object.create(null);
      var fresh = S.fresh || [];
      for (i = 0; i < fresh.length; i++) {
        var key = fresh[i];
        if (seen[key]) continue;
        seen[key] = 1;
        var idx = filmIndexByKey(key);
        if (idx >= 0 && upcomingInfo(idx).count) list.push(idx);
      }
    } else if (active === 'all') {
      var all = [];
      for (i = 0; i < S.films.length; i++) {
        var info = upcomingInfo(i);
        if (info.count) all.push({ idx: i, count: info.count });
      }
      all.sort(function (a, b) {
        return b.count - a.count ||
          S.films[a.idx][1].toLowerCase().localeCompare(S.films[b.idx][1].toLowerCase()) ||
          S.films[a.idx][0].localeCompare(S.films[b.idx][0]);
      });
      for (i = 0; i < all.length; i++) list.push(all[i].idx);
    } else {
      var keys = Object.keys(S.trending || {});
      keys.sort(function (a, b) {
        return (S.trending[a] || 0) - (S.trending[b] || 0) || String(a).localeCompare(String(b));
      });
      for (i = 0; i < keys.length && list.length < 15; i++) {
        var tidx = filmIndexByKey(keys[i]);
        if (tidx >= 0 && upcomingInfo(tidx).count) list.push(tidx);
      }
    }

    var tabs = [
      ['trending', '#/trending', 'Trending', 'flame'],
      ['new', '#/trending?view=new', 'New this week', 'sparkle'],
      ['all', '#/trending?view=all', 'All upcoming', 'film']
    ];
    var sub = '<nav class="subnav" aria-label="Trending view">';
    for (i = 0; i < tabs.length; i++) {
      sub += '<a href="' + tabs[i][1] + '" aria-label="' + tabs[i][2] + '"' +
        (tabs[i][0] === active ? ' aria-current="page"' : '') + '>' +
        uiIcon(tabs[i][3]) + '</a>';
    }
    sub += '</nav>';

    var html = '<div class="day-head page-head"><h1>Trending in Melbourne</h1>' +
      '<span class="count" aria-live="polite">' + list.length + ' film' +
      (list.length === 1 ? '' : 's') + '</span></div>' +
      '<p class="lede">What Melbourne is watching now, what just opened, and ' +
      'everything with an upcoming session in this build.</p>' + sub;
    if (!list.length) {
      html += '<div class="empty"><h2>No upcoming screenings</h2>' +
        '<p>There are no upcoming sessions for this view yet.</p></div>';
    } else {
      html += '<ol class="trend-list">';
      for (i = 0; i < list.length; i++) html += trendCard(list[i], i);
      html += '</ol>';
    }
    main.innerHTML = html;
    document.title = 'Trending in Melbourne \u2014 cinemelb';
  }

  /* --------------------------------------------------------------- offbeat */
  /* Independent rooms are the venues the export tags "independent". The
     page is film-first: a small tone-marked strip previews every room, then
     one poster card per film showing the next session. Each room carries its
     own cinema tone, and rooms missing from the table still render honestly. */
  var OFFBEAT_ROOMS = [
    { name: 'Astor Theatre St Kilda', short: 'Astor', tone: 'astor',
      eyebrow: 'St Kilda \u00b7 35mm & 70mm' },
    { name: 'Sun Theatre Yarraville', short: 'Sun', tone: 'sun',
      eyebrow: 'Yarraville \u00b7 heritage picture palace' },
    { name: 'Classic Elsternwick', short: 'Classic', tone: 'classic',
      eyebrow: 'Elsternwick \u00b7 repertory & new cinema' },
    { name: 'Lido Cinemas Hawthorn', short: 'Lido', tone: 'lido',
      eyebrow: 'Hawthorn \u00b7 rooftop & late sessions' },
    { name: 'Cinema Nova Melbourne', short: 'Nova', tone: 'nova',
      eyebrow: 'Carlton \u00b7 arthouse engine room' },
    { name: 'Thornbury Picture House', short: 'Thornbury', tone: 'thornbury',
      eyebrow: 'Thornbury \u00b7 single screen' },
    { name: 'Brunswick Picture House', short: 'Brunswick', tone: 'brunswick',
      eyebrow: 'Brunswick \u00b7 single screen' },
    { name: 'Cameo Cinemas', short: 'Cameo', tone: 'cameo',
      eyebrow: 'Belgrave \u00b7 outdoor & arthouse' },
    { name: 'ACMI (Australia Centre for the Moving Image)', short: 'ACMI', tone: 'acmi',
      eyebrow: 'Melbourne \u00b7 moving image & festivals' },
    { name: 'Chinatown Cinema Melbourne', short: 'Chinatown', tone: 'chinatown',
      eyebrow: 'Melbourne \u00b7 Chinese-language cinema' },
    { name: 'Eclipse Cinema', short: 'Eclipse', tone: 'eclipse',
      eyebrow: 'Collingwood \u00b7 single screen' },
    { name: 'FoMo Cinemas East Brunswick', short: 'FoMo', tone: 'fomo',
      eyebrow: 'Brunswick East \u00b7 boutique single screen' },
    { name: 'Metro Boronia', short: 'Metro', tone: 'metro',
      eyebrow: 'Boronia \u00b7 local independent' },
    { name: 'Moonlight Cinema Melbourne', short: 'Moonlight', tone: 'moonlight',
      eyebrow: 'South Yarra \u00b7 outdoor cinema' },
    { name: 'Pentridge Cinema', short: 'Pentridge', tone: 'pentridge',
      eyebrow: 'Coburg \u00b7 boutique arthouse' },
    { name: 'United Craigieburn', short: 'Craigieburn', tone: 'united',
      eyebrow: 'Craigieburn \u00b7 local independent' },
    { name: 'Waverley Cinemas', short: 'Waverley', tone: 'waverley',
      eyebrow: 'Mount Waverley \u00b7 local independent' }
  ];

  function venueProfile(name) {
    for (var i = 0; i < OFFBEAT_ROOMS.length; i++) {
      if (OFFBEAT_ROOMS[i].name === name) return OFFBEAT_ROOMS[i];
    }
    return null;
  }

  function initialsFor(name) {
    var words = String(name || '').replace(/[^A-Za-z0-9 ]/g, ' ').split(/\s+/);
    var out = '', i;
    for (i = 0; i < words.length && out.length < 2; i++) {
      if (words[i] && words[i].toLowerCase() !== 'the' && words[i].toLowerCase() !== 'of') {
        out += words[i].charAt(0).toUpperCase();
      }
    }
    return out || 'O';
  }

  function shortVenueName(name) {
    var prof = venueProfile(name);
    if (prof && prof.short) return prof.short;
    return String(name || '').replace(/\s*\([^)]*\)/g, '');
  }

  /* Retro is decided at export time (bundle flag); the year and programme-tag
     rule mirrors the catalog builder for bundles without the flag. */
  function isRetroFilm(film) {
    if (!film) return false;
    if (typeof film[16] === 'boolean') return film[16];
    var year = parseInt(film[2], 10);
    var genres = film[5] || [];
    return (year > 1900 && year <= 2005) ||
      genres.indexOf('Retrospective') >= 0 || genres.indexOf('Classic') >= 0;
  }

  /* Upcoming rows grouped by film, earliest first, with per-cinema counts.
     `accept(row, cinemaIndex, film, cinema)` selects which bookings belong
     to the view. */
  function groupUpcoming(accept) {
    var byKey = {}, list = [], i;
    for (i = 0; i < S.rowFilm.length; i++) {
      if (S.rowDate[i] < S.today || isPast(i)) continue;
      var ci = S.rowCinema[i], c = S.cinemas[ci];
      var f = S.films[S.rowFilm[i]];
      if (!c || !f || !accept(i, ci, f, c)) continue;
      var entry = byKey[f[0]];
      if (!entry) {
        entry = byKey[f[0]] = { film: f, rows: [], cinemas: {} };
        list.push(entry);
      }
      entry.rows.push(i);
      entry.cinemas[ci] = (entry.cinemas[ci] || 0) + 1;
    }
    for (i = 0; i < list.length; i++) {
      list[i].rows.sort(function (a, b) {
        return S.rowDate[a] - S.rowDate[b] ||
          S.rowMinute[a] - S.rowMinute[b] ||
          S.rowCinema[a] - S.rowCinema[b];
      });
    }
    list.sort(function (a, b) {
      var ra = a.rows[0], rb = b.rows[0];
      return S.rowDate[ra] - S.rowDate[rb] ||
        S.rowMinute[ra] - S.rowMinute[rb] ||
        a.film[1].localeCompare(b.film[1]) ||
        a.film[0].localeCompare(b.film[0]);
    });
    return list;
  }

  /* One film card for the Offbeat and Retro grids: poster, title, scores and
     the next session (day, time and cinema). */
  function filmCardTile(entry, extraClass) {
    var film = entry.film, next = entry.rows[0];
    var cinema = S.cinemas[S.rowCinema[next]];
    var nCin = 0;
    for (var k in entry.cinemas) {
      if (Object.prototype.hasOwnProperty.call(entry.cinemas, k)) nCin++;
    }
    var iso = S.bundle.dates[S.rowDate[next]];
    var day = relative(iso) || shortDay(iso);
    var time = clock(S.rowMinute[next]);
    var year = parseInt(film[2], 10);
    var where = nCin > 1 ? nCin + ' cinemas' : shortVenueName(cinema[0]);
    var bits = scoreBits(film);
    var meta = (year > 1800 ? esc(String(year)) + ' \u00b7 ' : '') +
      esc(where) + ' \u00b7 ' + esc(day) + ', ' + esc(time);
    return '<a class="tile ' + extraClass + '" href="#/film/' + encodeURIComponent(film[0]) + '"' +
      ' aria-label="' + esc(film[1] + ' \u2014 next ' + day + ' at ' + time + ' at ' + cinema[0]) + '">' +
      posterTile(film, 'tile-poster') +
      '<span class="tile-body">' +
        '<span class="tile-title">' + esc(film[1]) + '</span>' +
        (bits.length
          ? '<span class="tile-scores">' + bits.join(' <span class="msep">\u00b7</span> ') + '</span>'
          : '') +
        '<span class="tile-meta">' + meta + '</span>' +
      '</span></a>';
  }

  function renderOffbeat(main) {
    var i, j, ci, c, tags, weekEnd = Math.min(S.today + 7, S.bundle.dates.length);
    var weekRows = {};
    for (i = 0; i < S.rowFilm.length; i++) {
      if (S.rowDate[i] < S.today || S.rowDate[i] >= weekEnd || isPast(i)) continue;
      ci = S.rowCinema[i];
      (weekRows[ci] || (weekRows[ci] = [])).push(i);
    }

    var venues = [], profilesByName = {}, used = {};
    for (i = 0; i < OFFBEAT_ROOMS.length; i++) {
      profilesByName[OFFBEAT_ROOMS[i].name] = OFFBEAT_ROOMS[i];
    }
    for (i = 0; i < OFFBEAT_ROOMS.length; i++) {
      ci = venueIndexByName(OFFBEAT_ROOMS[i].name);
      if (ci < 0) continue;
      c = S.cinemas[ci];
      if ((c[5] || []).indexOf('independent') < 0) continue;
      venues.push({ ci: ci, cinema: c, profile: OFFBEAT_ROOMS[i] });
      used[c[0]] = 1;
    }
    var leftovers = [];
    for (ci = 0; ci < S.cinemas.length; ci++) {
      c = S.cinemas[ci];
      tags = c[5] || [];
      if (tags.indexOf('independent') < 0 || used[c[0]]) continue;
      leftovers.push({ ci: ci, cinema: c, profile: profilesByName[c[0]] ||
        { tone: 'other', eyebrow: (c[2] || 'Melbourne') + ' \u00b7 independent' } });
    }
    leftovers.sort(function (a, b) {
      return a.cinema[0].localeCompare(b.cinema[0]);
    });
    venues = venues.concat(leftovers);

    var films = groupUpcoming(function (row, ri, f, cinema) {
      return S.rowDate[row] < weekEnd && (cinema[5] || []).indexOf('independent') >= 0;
    });

    var html = '<div class="offbeat-page">' +
      '<section class="offbeat-hero">' +
        '<p class="offbeat-kicker">Independent \u00b7 repertory \u00b7 cult</p>' +
        '<h1>Offbeat</h1>' +
        '<p class="offbeat-hero-lede">Melbourne\u2019s independent cinemas, film first: every ' +
        'film on over the next seven days, and the rooms showing it.</p>' +
      '</section>' +
      '<div class="offbeat-zig" aria-hidden="true"></div>';

    if (venues.length) {
      html += '<section class="offbeat-rooms" aria-labelledby="offbeat-rooms-title">' +
        '<div class="offbeat-rooms-head"><h2 id="offbeat-rooms-title">Independent cinemas</h2>' +
        '<span>' + venues.length + ' rooms \u00b7 next 7 days</span></div>' +
        '<div class="offbeat-room-grid">';
      for (i = 0; i < venues.length; i++) {
        var item = venues[i], prof = item.profile, venue = item.cinema;
        var rowList = weekRows[item.ci] || [];
        var seenF = {}, filmCount = 0;
        for (j = 0; j < rowList.length; j++) {
          var fk = S.rowFilm[rowList[j]];
          if (!seenF[fk]) { seenF[fk] = 1; filmCount++; }
        }
        var meta = rowList.length
          ? filmCount + ' film' + (filmCount === 1 ? '' : 's') + ' \u00b7 ' +
            rowList.length + ' session' + (rowList.length === 1 ? '' : 's')
          : 'Nothing in the next 7 days';
        var href = '#/cinema/' + encodeURIComponent(venue[0]);
        html += '<a class="offbeat-room cine-' + esc(prof.tone) +
          (rowList.length ? '' : ' is-quiet') + '" href="' + esc(safeHref(href)) + '"' +
          ' aria-label="' + esc(venue[0] + ' \u2014 ' + meta) + '">' +
          '<span class="offbeat-room-mark" aria-hidden="true">' + esc(initialsFor(venue[0])) + '</span>' +
          '<span class="offbeat-room-body">' +
            '<span class="offbeat-room-name">' + esc(prof.short || venue[0]) + '</span>' +
            '<span class="offbeat-room-meta">' + esc(meta) + '</span>' +
          '</span></a>';
      }
      html += '</div></section>';
    }

    if (films.length) {
      html += '<section class="offbeat-section" aria-labelledby="offbeat-films-title">' +
        '<div class="offbeat-sec-head"><h2 id="offbeat-films-title">On the screens this week</h2>' +
        '<p>' + films.length + ' film' + (films.length === 1 ? '' : 's') +
        ' at Melbourne\u2019s independent cinemas over the next seven days.</p></div>' +
        '<div class="poster-grid offbeat-films">';
      for (i = 0; i < films.length; i++) html += filmCardTile(films[i], 'offbeat-film');
      html += '</div></section>';
    } else {
      html += '<div class="empty"><h2>No independent screenings</h2>' +
        '<p>No sessions are listed at independent cinemas over the next seven days.</p></div>';
    }

    html += '</div>';
    main.innerHTML = html;
    document.title = 'Offbeat \u2014 cinemelb';
  }

  /* --------------------------------------------------------------- retro */
  /* Retro films: pre-2006 releases plus retrospective/classic season titles,
     in every Melbourne cinema, ordered by their next session. */
  function renderRetro(main) {
    var films = groupUpcoming(function (row, ci, f) {
      return isRetroFilm(f);
    });
    var html = '<div class="offbeat-page retro-page">' +
      '<section class="offbeat-hero">' +
        '<p class="offbeat-kicker">Classics \u00b7 repertory \u00b7 revival</p>' +
        '<h1>Retro</h1>' +
        '<p class="offbeat-hero-lede">Films from 2005 and earlier, plus retrospective and ' +
        'classic seasons, with upcoming screenings across Melbourne.</p>' +
      '</section>' +
      '<div class="offbeat-zig" aria-hidden="true"></div>';
    if (films.length) {
      html += '<section class="offbeat-section" aria-labelledby="retro-films-title">' +
        '<div class="offbeat-sec-head"><h2 id="retro-films-title">Classics on the big screen</h2>' +
        '<p>' + films.length + ' film' + (films.length === 1 ? '' : 's') +
        ' with upcoming screenings.</p></div>' +
        '<div class="poster-grid offbeat-films retro-grid">';
      for (var i = 0; i < films.length; i++) html += filmCardTile(films[i], 'retro-film');
      html += '</div></section>';
    } else {
      html += '<div class="empty"><h2>No retro screenings</h2>' +
        '<p>No classic or retrospective sessions are listed in this build.</p></div>';
    }
    html += '</div>';
    main.innerHTML = html;
    document.title = 'Retro \u2014 cinemelb';
  }

  function stampText(value) {
    if (!value) return '';
    var d = new Date(value);
    if (isNaN(d.getTime())) return '';
    try {
      return new Intl.DateTimeFormat('en-AU', {
        timeZone: TZ, day: 'numeric', month: 'short', year: 'numeric',
        hour: 'numeric', minute: '2-digit'
      }).format(d);
    } catch (e) { return ''; }
  }

  function stampHtml(value) {
    var text = stampText(value);
    return text ? '<time datetime="' + esc(value) + '">' + esc(text) + '</time>' : '';
  }

  function freshnessBar(sessionValue, availabilityValue) {
    var sessWhen = stampText(sessionValue);
    var availWhen = availabilityValue ? stampText(availabilityValue) : '';
    return '<section class="freshness-bar" aria-labelledby="fresh-title">' +
      '<h2 class="fresh-title" id="fresh-title">' + uiIcon('clock') +
        'Data freshness</h2>' +
      '<dl class="fresh-list">' +
        '<div class="fresh-item"><dt>Session data</dt><dd>' +
          (sessWhen ? stampHtml(sessionValue) : 'Not recorded') + '</dd></div>' +
        '<div class="fresh-item"><dt>Availability data</dt><dd>' +
          (availWhen ? stampHtml(availabilityValue)
            : '<span class="fresh-missing">Not included in this build</span>') + '</dd></div>' +
      '</dl>' +
      '<p class="fresh-note">Melbourne time. Session data is rebuilt from cinema listings; ' +
        'availability comes from ticket checks and can lag behind.</p>' +
    '</section>';
  }

  function usageMetric(label, value, note, icon) {
    return '<div class="usage-metric">' +
      '<span class="usage-label">' + uiIcon(icon) + '<span>' + esc(label) + '</span></span>' +
      '<strong class="usage-value">' + esc(Number(value || 0).toLocaleString('en-AU')) + '</strong>' +
      (note ? '<span class="usage-note">' + esc(note) + '</span>' : '') +
      '</div>';
  }

  function usageSection(usage) {
    var days = Number(usage.window_days || 14);
    var traffic = usage.traffic || {};
    var views = traffic.views || {};
    var clones = traffic.clones || {};
    var stats = usage.repo_stats || {};
    var href = safeHref(usage.repo_url);
    var stamp = stampHtml(usage.fetched_at);
    var commitNote = stats.commits_14d != null
      ? stats.commits_14d + ' in last ' + days + 'd \u00b7 ' +
        (stats.active_days_14d || 0) + ' active day' + (stats.active_days_14d === 1 ? '' : 's')
      : 'Last 30 days';
    return '<section class="usage-panel" aria-labelledby="usage-title">' +
      '<div class="usage-head">' +
        '<div class="usage-title"><p class="usage-kicker">Open project</p>' +
        '<h2 id="usage-title">Recent repository activity</h2></div>' +
        (href ? '<a class="usage-repo" href="' + esc(safeHref(href)) +
          '" target="_blank" rel="noopener noreferrer" aria-label="' +
          esc(usage.repo + ' on GitHub') + '">' + uiIcon('github') + '</a>' : '') +
        '<p class="usage-note">GitHub traffic and activity for the code repository, last ' +
          days + ' days. These are repository views and clones, not analytics for this site.</p>' +
      '</div>' +
      '<div class="usage-grid">' +
        usageMetric('Repository views', views.count,
          (views.uniques || 0) + ' unique viewers', 'eye') +
        usageMetric('Repository clones', clones.count,
          (clones.uniques || 0) + ' unique cloners', 'copy') +
        usageMetric('Stars', stats.stars, (stats.forks || 0) + ' forks \u00b7 ' +
          (stats.watchers || 0) + ' watching', 'star') +
        usageMetric('Commits \u00b7 30 days', stats.commits_30d, commitNote, 'commit') +
      '</div>' +
      (stamp ? '<p class="usage-stamp">Usage snapshot ' + stamp +
        ' \u00b7 Melbourne time</p>' : '') +
    '</section>';
  }

  function statCard(label, value, note, icon) {
    return '<div class="stat-card">' +
      '<span class="stat-label">' + uiIcon(icon) + '<span>' + esc(label) + '</span></span>' +
      '<strong class="stat-value">' + esc(String(value)) + '</strong>' +
      (note ? '<span class="stat-note">' + esc(note) + '</span>' : '') +
      '</div>';
  }

  function statRow(name, count, total, href) {
    var pct = total > 0 ? Math.max(0, Math.min(100, Math.round(count / total * 100))) : 0;
    var statHref = href ? safeHref(href) : '';
    var label = statHref
      ? '<a class="stat-name" href="' + esc(safeHref(href)) + '"' +
        (statHref.indexOf('#/cinema/') === 0
          ? ' aria-label="' + esc('Open the cinema page for ' + name) + '"' : '') +
        '>' + esc(name) + '</a>'
      : '<span class="stat-name">' + esc(name) + '</span>';
    return '<li class="stat-row">' + label +
      '<span class="stat-count">' + Number(count).toLocaleString('en-AU') + '</span>' +
      '<span class="stat-bar" aria-hidden="true"><span style="width:' + pct + '%"></span></span>' +
      '</li>';
  }

  function renderStats(main, windowKey) {
    var active = windowKey === '30d' || windowKey === 'all' ? windowKey : '7d';
    var dates = S.bundle.dates;
    var start = S.today;
    var end = active === 'all' ? dates.length
      : Math.min(dates.length, start + (active === '30d' ? 30 : 7));
    var daily = [], i;
    for (i = start; i < end; i++) daily.push(0);

    var total = 0;
    var filmSet = Object.create(null), cinemaSet = Object.create(null);
    var chainMap = Object.create(null), venueMap = Object.create(null);
    for (i = 0; i < S.rowFilm.length; i++) {
      var di = S.rowDate[i];
      if (di < start || di >= end || isPast(i)) continue;
      total++;
      filmSet[S.rowFilm[i]] = 1;
      var ci = S.rowCinema[i];
      cinemaSet[ci] = 1;
      var cinema = S.cinemas[ci] || [];
      var chain = cinema[1] || 'Independent';
      var venue = cinema[0] || 'Unknown venue';
      chainMap[chain] = (chainMap[chain] || 0) + 1;
      venueMap[venue] = (venueMap[venue] || 0) + 1;
      daily[di - start]++;
    }

    var maxDay = 0, busiestIdx = -1;
    for (i = 0; i < daily.length; i++) {
      if (daily[i] > maxDay) { maxDay = daily[i]; busiestIdx = i; }
    }
    var busiestValue = busiestIdx >= 0 ? shortDay(dates[start + busiestIdx]) : '\u2014';
    var busiestNote = busiestIdx >= 0
      ? maxDay + ' session' + (maxDay === 1 ? '' : 's') : 'No sessions';

    function topEntries(map) {
      return Object.keys(map).sort(function (a, b) {
        return map[b] - map[a] || a.toLowerCase().localeCompare(b.toLowerCase());
      }).slice(0, 5).map(function (k) { return [k, map[k]]; });
    }
    var chains = topEntries(chainMap);
    var venues = topEntries(venueMap);
    var chainsMax = chains.length ? chains[0][1] : 1;
    var venuesMax = venues.length ? venues[0][1] : 1;

    var tabs = [
      ['7d', '#/stats', '7 days', 'calendar'],
      ['30d', '#/stats?window=30d', '30 days', 'history'],
      ['all', '#/stats?window=all', 'All upcoming', 'film']
    ];
    var sub = '<nav class="subnav" aria-label="Stats window">';
    for (i = 0; i < tabs.length; i++) {
      sub += '<a href="' + tabs[i][1] + '" aria-label="' + tabs[i][2] + '"' +
        (tabs[i][0] === active ? ' aria-current="page"' : '') + '>' +
        uiIcon(tabs[i][3]) + '</a>';
    }
    sub += '</nav>';

    var freshness = freshnessBar(
      S.bundle.generated,
      S.bundle.availability && S.bundle.availability.generated_at);

    var html = '<div class="day-head page-head"><h1>Melbourne cinema stats</h1>' +
      '<span class="count" aria-live="polite">' + total.toLocaleString('en-AU') +
      ' upcoming session' + (total === 1 ? '' : 's') + '</span></div>' +
      '<p class="lede">How much is on across Melbourne cinemas in the selected window.</p>' + sub +
      freshness +
      '<div class="stats-grid">' +
        statCard('Upcoming sessions', total.toLocaleString('en-AU'), 'Sessions in this range', 'ticket') +
        statCard('Films on screen', Object.keys(filmSet).length.toLocaleString('en-AU'), 'Distinct films', 'film') +
        statCard('Cinemas open', Object.keys(cinemaSet).length.toLocaleString('en-AU'), 'Venues with sessions', 'screen') +
        statCard('Busiest day', busiestValue, busiestNote, 'calendar') +
      '</div>';

    if (!total) {
      html += '<div class="empty"><h2>No sessions in this range</h2>' +
        '<p>Try a wider window or check back after the next listing update.</p></div>';
    }

    var dailyRows = '';
    for (i = 0; i < daily.length; i++) {
      dailyRows += statRow(shortDay(dates[start + i]), daily[i], maxDay || 1,
        '#/day/' + encodeURIComponent(dates[start + i]));
    }
    var chainRows = '';
    for (i = 0; i < chains.length; i++) chainRows += statRow(chains[i][0], chains[i][1], chainsMax);
    var venueRows = '';
    for (i = 0; i < venues.length; i++) venueRows += statRow(venues[i][0], venues[i][1], venuesMax,
      '#/cinema/' + encodeURIComponent(venues[i][0]));

    html += '<section class="stats-section"><h2>' + uiIcon('calendar') +
      '<span>Sessions by day</span></h2>' +
      '<ol class="stat-list">' + dailyRows + '</ol></section>' +
      '<section class="stats-section"><h2>' + uiIcon('bars') +
      '<span>Top chains</span></h2>' +
      '<ol class="stat-list">' + chainRows + '</ol></section>' +
      '<section class="stats-section"><h2>' + uiIcon('pin') +
      '<span>Top venues</span></h2>' +
      '<ol class="stat-list">' + venueRows + '</ol></section>' +
      (S.bundle.usage ? usageSection(S.bundle.usage) : '');

    main.innerHTML = html;
    document.title = 'Melbourne cinema stats \u2014 cinemelb';
  }

  function cinemaRow(cinemaIdx, nextRow, sessionCount) {
    var c = S.cinemas[cinemaIdx], tags = c[5] || [], tagHtml = '';
    for (var t = 0; t < tags.length && t < 4; t++) {
      if (tags[t] !== 'independent') {
        tagHtml += '<span class="tag">' + esc(tags[t]) + '</span>';
      }
    }
    var when = 'No sessions in this build';
    if (nextRow != null) {
      var iso = S.bundle.dates[S.rowDate[nextRow]], rel = relative(iso);
      when = (S.rowDate[nextRow] > S.today ? 'Nothing showing today \u00b7 ' : '') +
        'Next ' + clock(S.rowMinute[nextRow]) + ' ' +
        (rel ? rel.toLowerCase() : coverDay(iso)) + ' \u00b7 ' +
        sessionCount.toLocaleString('en-AU') + ' session' +
        (sessionCount === 1 ? '' : 's') + ' ahead';
    }
    var todayHref = '#/cinema/' + encodeURIComponent(c[0]);
    return '<li class="cine"><div class="cine-head">' +
      '<h3 class="cine-name"><a class="cine-link" href="' + todayHref +
      '" aria-label="' + esc('Open the cinema page for ' + c[0]) + '">' +
      venueNameHtml(c) + '</a></h3>' +
      (c[2] && !suburbInName(c) ? '<span class="cine-sub">' + esc(c[2]) + '</span>' : '') +
      venueActions(cinemaIdx) + '</div>' +
      (c[3] ? '<p class="cine-addr">' + esc(c[3]) + '</p>' : '') +
      (tagHtml ? '<div class="cine-tags">' + tagHtml + '</div>' : '') +
      seatingLine(cinemaIdx, false) +
      '<p class="cine-next">' + esc(when) + '</p></li>';
  }

  function groupByFilm(rows) {
    var groups = new Map();
    for (var i = 0; i < rows.length; i++) {
      var f = S.rowFilm[rows[i]];
      var g = groups.get(f);
      if (!g) groups.set(f, g = []);
      g.push(rows[i]);
    }
    return groups;
  }

  /* One comparable score for "top rated": normalise whichever sources exist to
     0..1 and average them, so IMDb 8.0 (0.80) and Metascore 80 (0.80) agree,
     and a film with only one source is not penalised for the missing one. */
  function filmRating(film) {
    var vals = [];
    if (film && film[10] > 0) vals.push(film[10] / 10);
    if (film && film[11] != null) vals.push(film[11] / 100);
    if (film && film[12] > 0) vals.push(film[12] / 100);
    if (!vals.length) return null;
    var sum = 0;
    for (var i = 0; i < vals.length; i++) sum += vals[i];
    return sum / vals.length;
  }

  function ratingOfRows(rows) {
    if (!rows || !rows.length) return null;
    return filmRating(S.films[S.rowFilm[rows[0]]]);
  }

  function bestRatingOf(rows) {
    var best = null;
    for (var i = 0; i < rows.length; i++) {
      var value = filmRating(S.films[S.rowFilm[rows[i]]]);
      if (value != null && (best === null || value > best)) best = value;
    }
    return best;
  }

  function firstMinuteOf(rows) {
    var first = Infinity;
    for (var i = 0; i < rows.length; i++) first = Math.min(first, S.rowMinute[rows[i]]);
    return first;
  }

  /* Travel-aware ordering: the leave-by minute for the best session in the
     group under one mode, so "Soonest by PT" can prefer a better-connected
     venue over an earlier one. Without a place, callers fall back to start
     time; past sessions never win a slot. */
  function travelLead(km, mode) {
    return mode === 'pt' ? transitMinutes(km) : driveMinutes(km);
  }

  function bestLeaveOf(rows, mode) {
    var best = Infinity;
    for (var i = 0; i < rows.length; i++) {
      if (isPast(rows[i])) continue;
      var km = kmTo(S.rowCinema[rows[i]]);
      if (km == null) continue;
      var leave = minutesUntil(rows[i]) - travelLead(km, mode);
      if (leave < best) best = leave;
    }
    return best;
  }

  function sortNeedsPlace(value) {
    return value === 'near' || value === 'car' || value === 'pt';
  }

  /* Ascending leave-by order for one travel mode, then the passed tiebreak.
     Shared by film-card and cinema-card grouping so the two pivots agree. */
  function byLeave(rowsA, rowsB, mode, tie) {
    var la = bestLeaveOf(rowsA, mode);
    var lb = bestLeaveOf(rowsB, mode);
    if (!isFinite(la)) la = Infinity;
    if (!isFinite(lb)) lb = Infinity;
    return la - lb || tie();
  }

  /* Order film cards by the chosen sort. Distance was the implicit order once
     a location was set; it is now one option among six, so "Soonest" means
     soonest even for someone who has typed a suburb. */
  function orderFilms(groups) {
    var order = Array.from(groups.keys());
    var mode = S.sort;
    if (sortNeedsPlace(mode) && !S.place) mode = 'soonest';

    if (mode === 'title') {
      order.sort(function (a, b) {
        return S.films[a][1].localeCompare(S.films[b][1]);
      });
    } else if (mode === 'rating') {
      order.sort(function (a, b) {
        var ra = ratingOfRows(groups.get(a));
        var rb = ratingOfRows(groups.get(b));
        if (ra === null) ra = -1;
        if (rb === null) rb = -1;
        return rb - ra ||
          nextTime(groups.get(a)) - nextTime(groups.get(b)) ||
          S.films[a][1].localeCompare(S.films[b][1]);
      });
    } else if (mode === 'car' || mode === 'pt') {
      order.sort(function (a, b) {
        return byLeave(groups.get(a), groups.get(b), mode, function () {
          return nextTime(groups.get(a)) - nextTime(groups.get(b)) ||
            S.films[a][1].localeCompare(S.films[b][1]);
        });
      });
    } else if (mode === 'near') {
      order.sort(function (a, b) {
        var da = nearestOf(groups.get(a)), db = nearestOf(groups.get(b));
        da = da ? da.km : Infinity;
        db = db ? db.km : Infinity;
        return da - db || nextTime(groups.get(a)) - nextTime(groups.get(b));
      });
    } else {
      order.sort(function (a, b) {
        return nextTime(groups.get(a)) - nextTime(groups.get(b));
      });
    }
    return order;
  }

  function dayByFilm(rows) {
    var groups = groupByFilm(rows);
    var order = orderFilms(groups);
    var html = '<div class="films">';
    for (var k = 0; k < order.length; k++) {
      html += filmCard(order[k], groups.get(order[k]));
    }
    return html + '</div>';
  }

  /* "Starting soon" is the first decision on today's page: what can I still
     catch, and how far away is it? One row per film, at most five. Without a
     place the order is start time; with one it is leave-by time, so a nearby
     9:30 session can outrank a distant 9:10. */
  function soonPicks(rows) {
    var byFilm = Object.create(null);
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var mins = minutesUntil(row);
      if (mins < 0 || mins > SOON_WINDOW || S.rowSold[row] === 1) continue;
      if (leavesTooLittleTime(row)) continue;
      var km = S.place ? kmTo(S.rowCinema[row]) : null;
      var leave = mins - (km == null ? 0 : driveMinutes(km) + 5);
      var film = S.rowFilm[row];
      var prev = byFilm[film];
      if (!prev || leave < prev.leave) {
        byFilm[film] = { row: row, leave: leave, mins: mins };
      }
    }
    var picks = [];
    for (var key in byFilm) picks.push(byFilm[key]);
    picks.sort(function (a, b) {
      return a.leave - b.leave || a.mins - b.mins;
    });
    return picks.slice(0, SOON_LIMIT);
  }

  function soonRow(pick) {
    var row = pick.row;
    var film = S.films[S.rowFilm[row]];
    var cinema = S.cinemas[S.rowCinema[row]];
    var minute = S.rowMinute[row];
    var iso = S.bundle.dates[S.rowDate[row]];
    var url = S.rowUrl[row] >= 0 ? safeHref(S.bundle.urls[S.rowUrl[row]]) : '';
    var time = '<span class="time">' + clock(minute) + '</span>' +
      (url ? '<span class="st-buy">' + venueIcon('ticket') + '</span>' : '');
    var when = url
      ? '<a class="soon-time" href="' + esc(safeHref(url)) + '" target="_blank"' +
        ' rel="noopener noreferrer" title="Buy tickets for ' + esc(clock(minute)) +
        ' at ' + esc(cinema[0]) + '" aria-label="Tickets for ' +
        esc(clock(minute)) + ' at ' + esc(cinema[0]) + ', ' + esc(longDay(iso)) + '">' +
        time + '</a>'
      : '<span class="soon-time">' + time + '</span>';
    var meta = [];
    if (cinema[0]) meta.push(venueLinkHtml(cinema));
    if (cinema[2] && !suburbInName(cinema)) meta.push(esc(cinema[2]));
    var sep = ' <span class="msep">\u00b7</span> ';
    var km = S.place ? kmTo(S.rowCinema[row]) : null;
    if (km != null) {
      meta.push('<span class="mrest">' + esc(fmtKm(km)) + ' ' +
        travelBits(km, S.rowCinema[row]) + '</span>');
    }
    var mins = minutesUntil(row);
    return '<li class="soon-row">' +
      '<span class="soon-when">' + when +
        '<span class="soon-in">' + (mins <= 1 ? 'now' : 'in ' + mins + ' min') +
        '</span></span>' +
      '<span class="soon-body">' +
        '<a class="soon-title" href="#/film/' + encodeURIComponent(film[0]) + '">' +
        esc(film[1]) + '</a>' +
        '<span class="soon-meta">' + meta.join(sep) + '</span>' +
      '</span></li>';
  }

  function soonIsOpen() {
    if (S.soonOpen === 'open') return true;
    if (S.soonOpen === 'closed') return false;
    return !(window.matchMedia && window.matchMedia('(max-width: 640px)').matches);
  }

  function startingSoon(rows, isToday) {
    if (!isToday) return '';
    var picks = soonPicks(rows);
    if (!picks.length) return '';
    var html = '<details class="soon"' + (soonIsOpen() ? ' open' : '') + '>' +
      '<summary class="soon-head"><h2 id="soon-head">Starting soon</h2>' +
      '<span class="soon-count">' + picks.length + ' film' +
      (picks.length === 1 ? '' : 's') + ' \u00b7 next 2 hours</span>' +
      '<svg class="soon-caret" viewBox="0 0 16 16" aria-hidden="true" focusable="false">' +
      '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6"' +
      ' stroke-linecap="round" stroke-linejoin="round"/></svg></summary>' +
      '<ol class="soon-list">';
    for (var i = 0; i < picks.length; i++) {
      html += soonRow(picks[i]);
    }
    return html + '</ol></details>';
  }

  /* The grid is the browsing view: one poster per film, same ordering as the
     list, and the tile is the link into the film's page. */
  function dayByFilmGrid(rows) {
    var groups = groupByFilm(rows);
    var order = orderFilms(groups);
    var html = '<div class="poster-grid">';
    for (var k = 0; k < order.length; k++) {
      html += filmTile(order[k], groups.get(order[k]), true);
    }
    return html + '</div>';
  }

  function cinemaCountOf(rows) {
    var seen = Object.create(null);
    var n = 0;
    for (var i = 0; i < rows.length; i++) {
      var c = S.rowCinema[rows[i]];
      if (!seen[c]) { seen[c] = 1; n++; }
    }
    return n;
  }

  function earliestOf(rows) {
    var best = null;
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (isPast(r)) continue;
      if (best === null ||
          S.rowDate[r] < S.rowDate[best] ||
          (S.rowDate[r] === S.rowDate[best] && S.rowMinute[r] < S.rowMinute[best])) {
        best = r;
      }
    }
    return best;
  }

  function nextTimeLabel(row, sameDay) {
    if (!row) return 'No upcoming sessions';
    if (sameDay) return 'from ' + clock(S.rowMinute[row]);
    var iso = S.bundle.dates[S.rowDate[row]];
    var rel = relative(iso);
    if (rel === 'Today') return 'from ' + clock(S.rowMinute[row]);
    if (rel === 'Tomorrow') return 'tomorrow ' + clock(S.rowMinute[row]);
    return coverDay(iso) + ' ' + clock(S.rowMinute[row]);
  }

  function filmTile(filmIdx, rows, sameDay, includeHistory) {
    var film = S.films[filmIdx];
    var upcoming = [];
    var past = [];
    for (var i = 0; i < rows.length; i++) {
      if (isPast(rows[i])) past.push(rows[i]);
      else upcoming.push(rows[i]);
    }
    var soon = earliestOf(upcoming);
    var n = cinemaCountOf(upcoming);
    var meta;
    if (soon) {
      meta = '<span class="tile-cinemas">' + n + (n === 1 ? ' cinema · ' : ' cinemas · ') +
        '</span><span class="tile-when">' + esc(nextTimeLabel(soon, sameDay)) +
        '</span>';
    } else if (past.length) {
      var lastPast = past[0];
      for (var pi = 1; pi < past.length; pi++) {
        var pr = past[pi];
        if (S.rowDate[pr] > S.rowDate[lastPast] ||
            (S.rowDate[pr] === S.rowDate[lastPast] &&
             S.rowMinute[pr] > S.rowMinute[lastPast])) lastPast = pr;
      }
      meta = '<span class="tile-when">No upcoming sessions \u00b7 ' + past.length +
        ' past (last ' + esc(coverDay(S.bundle.dates[S.rowDate[lastPast]])) + ')</span>';
    } else {
      meta = '<span class="tile-when">No upcoming sessions</span>';
    }
    var bits = scoreBits(film);
    return '<a class="tile" href="#/film/' + encodeURIComponent(film[0]) +
      (includeHistory ? '?history=1' : '') + '">' +
      posterTile(film, 'tile-poster') +
      '<span class="tile-body">' +
        '<span class="tile-title">' + esc(film[1]) + '</span>' +
        filmBadges(film) +
        (bits.length
          ? '<span class="tile-scores">' + bits.join(' <span class="msep">·</span> ') +
            '</span>'
          : '') +
        '<span class="tile-meta">' + meta + '</span>' +
      '</span></a>';
  }

  /* A day holds ~1,900 sessions, so "by cinema" collapses each venue into one
     expandable card rather than listing every session. */
  function dayByCinema(rows) {
    var byCinema = new Map();
    for (var i = 0; i < rows.length; i++) {
      var c = S.rowCinema[rows[i]];
      var g = byCinema.get(c);
      if (!g) byCinema.set(c, g = []);
      g.push(rows[i]);
    }
    var order = Array.from(byCinema.keys());
    var mode = S.sort;
    if (sortNeedsPlace(mode) && !S.place) mode = 'soonest';
    var lead = imaxLeadCinema();
    order.sort(function (a, b) {
      var leadCmp = leadFirst(lead, a, b);
      if (leadCmp) return leadCmp;
      var byName = S.cinemas[a][0].localeCompare(S.cinemas[b][0]);
      if (mode === 'near') {
        var da = kmTo(a), db = kmTo(b);
        if (da != null || db != null) {
          return (da == null ? Infinity : da) - (db == null ? Infinity : db) || byName;
        }
        return byName;
      }
      if (mode === 'car' || mode === 'pt') {
        return byLeave(byCinema.get(a), byCinema.get(b), mode, function () {
          return firstMinuteOf(byCinema.get(a)) - firstMinuteOf(byCinema.get(b)) || byName;
        });
      }
      if (mode === 'rating') {
        var ra = bestRatingOf(byCinema.get(a));
        var rb = bestRatingOf(byCinema.get(b));
        if (ra === null) ra = -1;
        if (rb === null) rb = -1;
        return rb - ra ||
          firstMinuteOf(byCinema.get(a)) - firstMinuteOf(byCinema.get(b)) || byName;
      }
      if (mode === 'title') return byName;
      return firstMinuteOf(byCinema.get(a)) - firstMinuteOf(byCinema.get(b)) || byName;
    });

    var html = '<div class="films">';
    for (var k = 0; k < order.length; k++) {
      html += cinemaCard(order[k], byCinema.get(order[k]));
    }
    return html + '</div>';
  }

  function cinemaCard(cinemaIdx, rows) {
    var cinema = S.cinemas[cinemaIdx];
    var byFilm = groupByFilm(rows);
    var order = orderFilms(byFilm);
    var first = 24 * 60;
    for (var i = 0; i < rows.length; i++) first = Math.min(first, S.rowMinute[rows[i]]);

    var meta = byFilm.size + ' film' + (byFilm.size === 1 ? '' : 's') +
      ' \u00b7 ' + rows.length + ' session' + (rows.length === 1 ? '' : 's');
    var body = venueMeta(cinemaIdx, true) + seatingLine(cinemaIdx, true);
    for (var k = 0; k < order.length; k++) {
      var film = S.films[order[k]];
      var times = byFilm.get(order[k]).slice().sort(function (a, b) {
        return S.rowMinute[a] - S.rowMinute[b];
      });
      body += '<div class="venue">' +
        '<div class="venue-head"><span class="venue-name">' + esc(film[1]) + '</span>' +
        (film[3] ? '<span class="venue-sub">' + esc(film[3]) + '</span>' : '') +
        (film[4] ? '<span class="venue-sub">' + film[4] + ' min</span>' : '') +
        '</div><div class="sessions">' + sessions(times) + '</div></div>';
    }

    var near = S.place ? nearestOf(rows) : null;
    var key = S.activeRouteKey + '|c|' + cinemaIdx;
    var open = !!S.cardsOpen[key];
    return '<details class="film cinema-card" data-card-key="' + esc(key) + '"' +
      (open ? ' open' : '') + '>' +
      '<summary><div class="film-main">' +
        '<h2 class="film-title">' + venueLinkHtml(cinema) + '</h2>' +
        metaLine(null, meta, near) +
      '</div>' +
      '<div class="film-times"><span class="time">from ' + clock(first) + '</span></div>' +
      '</summary>' +
      '<div class="film-body"' + cardBodyAttrs(key, open, body) + '>' +
        (open ? body : '') + '</div></details>';
  }

  /* "By time" pivots the day: the same film cards, but split into the part of
     the day their sessions fall in. A film playing at 1pm and 7pm appears in
     both the afternoon and the evening, which is the point of the pivot. */
  function dayByTime(rows) {
    var html = '';
    for (var b = 0; b < TIME_BUCKETS.length; b++) {
      var bucket = TIME_BUCKETS[b];
      var inBucket = [];
      for (var i = 0; i < rows.length; i++) {
        var m = S.rowMinute[rows[i]];
        if (m >= bucket.from && m < bucket.to) inBucket.push(rows[i]);
      }
      if (!inBucket.length) continue;
      var groups = groupByFilm(inBucket);
      var order = orderFilms(groups);
      html += '<details class="time-block" open><summary class="time-head">' +
        esc(bucket.name) +
        '<span class="count">' + inBucket.length + ' session' +
        (inBucket.length === 1 ? '' : 's') + ' · ' + groups.size + ' film' +
        (groups.size === 1 ? '' : 's') + '</span></summary><div class="films">';
      for (var k = 0; k < order.length; k++) {
        html += filmCard(order[k], groups.get(order[k]), bucket.slug);
      }
      html += '</div></details>';
    }
    return html;
  }

  function nextTime(rows) {
    var best = Infinity;
    for (var i = 0; i < rows.length; i++) {
      var m = S.rowMinute[rows[i]];
      if (m < best && !isPast(rows[i])) best = m;
    }
    return best === Infinity ? 30 * 60 : best;
  }

  function filmCard(filmIdx, rows, scopeSlug) {
    var film = S.films[filmIdx];
    var sorted = rows.slice().sort(function (a, b) {
      return S.rowMinute[a] - S.rowMinute[b];
    });

    var venues = Object.create(null);
    var venueCount = 0;
    for (var i = 0; i < sorted.length; i++) {
      var c = S.rowCinema[sorted[i]];
      if (!venues[c]) { venues[c] = 1; venueCount++; }
    }

    var times = '';
    // One pill per distinct start time: "10am 10am 10am" wastes the row. Three
    // is the most that fits a 320px card without wrapping, and a film with three
    // or fewer shows every time it has (D-023).
    var distinct = [];
    var lastMinute = -1;
    for (var d = 0; d < sorted.length; d++) {
      var dm = S.rowMinute[sorted[d]];
      if (dm !== lastMinute) { distinct.push(sorted[d]); lastMinute = dm; }
    }
    var shown = 0;
    for (var j = 0; j < distinct.length && shown < 3; j++) {
      var r = distinct[j];
      var soon = isSoonShowing(r);
      times += '<span class="time' + (soon ? ' is-soon' : '') + '">' +
        clock(S.rowMinute[r]) + '</span>';
      shown++;
    }
    if (distinct.length > shown) {
      times += '<span class="more">+' + (distinct.length - shown) + '</span>';
    }
    // Flag scarce seats on the collapsed card: the earliest session that is
    // front-rows-only or accessible-only, else the earliest limited session in
    // chronological order, so the cue names a real venue/time match.
    var scarce = null, limited = null;
    for (var a = 0; a < sorted.length; a++) {
      var av = availabilityOf(sorted[a]);
      if (!av) continue;
      if (av[0] === 2 || av[0] === 4) { scarce = { row: sorted[a], av: av }; break; }
      if (av[0] === 1 && !limited) limited = { row: sorted[a], av: av };
    }
    if (!scarce) scarce = limited;
    var scarceVenueHtml = scarce ? venueLinkHtml(S.cinemas[S.rowCinema[scarce.row]]) : '';
    var availLine = scarce
      ? '<p class="film-avail">' + availabilityTag(scarce.av, scarce.row) +
        '<span class="film-avail-time"> at ' + clock(S.rowMinute[scarce.row]) +
        (scarceVenueHtml ? ' \u00b7 ' + scarceVenueHtml : '') + '</span></p>'
      : '';

    // Name a venue instead of only counting cinemas: under the IMAX filter
    // the flagship/lead screen is first even if a nearer one also shows it;
    // otherwise with a place the nearest one, and without one the next session.
    var lead = imaxLeadCinema();
    var leadInRows = lead >= 0 && !!venues[lead];
    var near = S.place ? nearestOf(sorted) : null;
    var nearIdx = near ? near.idx : null;
    if (leadInRows) {
      nearIdx = lead;
      var leadKm = S.place ? kmTo(lead) : null;
      if (leadKm != null) near = { km: leadKm, idx: lead };
      else near = null;
    }
    var venueIdx = nearIdx != null ? nearIdx
      : (sorted.length ? S.rowCinema[sorted[0]] : -1);
    var metaHtml = venueIdx >= 0
      ? venueLinkHtml(S.cinemas[venueIdx]) +
        (venueCount > 1 ? ' +' + (venueCount - 1) : '')
      : 'No upcoming sessions';
    if (film[3]) metaHtml += ' \u00b7 ' + esc(film[3]);
    if (film[4]) metaHtml += ' \u00b7 ' + film[4] + ' min';

    var poster = posterTile(film, '');
    // A card inside a time section links to the film page already scoped to
    // that section, so the page shows the times the card just showed.
    var scope = bucketBySlug(scopeSlug);
    var filmHref = '#/film/' + encodeURIComponent(film[0]) +
      (scope ? '?time=' + encodeURIComponent(scope.slug) : '');
    var openLabel = 'Open the film page for ' + film[1] +
      (scope ? ', ' + scope.name + ' sessions' : '');
    var cardKey = S.activeRouteKey + '|f|' + filmIdx + '|' + (scopeSlug || '');
    var cardOpen = !!S.cardsOpen[cardKey];
    var bodyHtml = scoreChips(film) +
      (film[7] ? '<p class="synopsis">' + esc(film[7]) + '</p>' : '') +
      venueBlocks(sorted) +
      '<p class="film-link"><a href="' + filmHref + '">' +
      (scope ? 'All ' + esc(scope.name.toLowerCase()) + ' times for this film →'
             : 'All times for this film →') +
      '</a></p>';
    return '<div class="film film-card" data-film="' + filmIdx + '">' +
      '<details class="film-details" data-card-key="' + esc(cardKey) + '"' +
      (cardOpen ? ' open' : '') + '>' +
      '<summary>' + poster +
      '<div class="film-main">' +
        '<div class="film-head"><h2 class="film-title">' + esc(film[1]) + '</h2>' +
        filmBadges(film) + '</div>' +
        metaLine(film, '', near, metaHtml) +
        (times ? '<div class="film-times">' + times + '</div>' : '') +
        availLine +
      '</div>' +
      '</summary>' +
      '<div class="film-body"' + cardBodyAttrs(cardKey, cardOpen, bodyHtml) + '>' +
        (cardOpen ? bodyHtml : '') + '</div></details>' +
      // Separate sibling control, visible even while the details is closed:
      // the summary discloses, this link navigates. No nested interactive
      // content and no click conflict.
      '<a class="film-open" href="' + filmHref + '"' +
        ' aria-label="' + esc(openLabel) + '">' +
        '<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">' +
        '<path d="M7.5 4.5 13 10l-5.5 5.5" fill="none" stroke="currentColor"' +
        ' stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg></a>' +
      '</div>';
  }

  /* A cover is a tile with the fallback letter behind the image: if the remote
     poster 404s, removing the image reveals the letter instead of a gap. */
  function initials(title) {
    var words = String(title || '').replace(/[^\w\s'&-]/g, ' ').split(/\s+/);
    var keep = [];
    for (var i = 0; i < words.length && keep.length < 2; i++) {
      var w = words[i];
      if (!w || /^(the|a|an|of|and|to|in|for|at|on)$/i.test(w)) continue;
      keep.push(w.charAt(0).toUpperCase());
    }
    return keep.join('') || '?';
  }

  function posterTile(film, extra) {
    var cls = 'poster' + (extra ? ' ' + extra : '');
    var fallback = '<span class="poster-fallback" aria-hidden="true">' +
      esc(initials(film[1])) + '</span>';
    if (!film[6]) return '<span class="' + cls + ' poster-none">' + fallback + '</span>';
    return '<span class="' + cls + '">' + fallback +
      '<img src="' + esc(safeHref(film[6])) + '" alt="" loading="lazy" ' +
      'referrerpolicy="no-referrer" onerror="this.remove()"></span>';
  }

  /* Scores lead the card's meta line so "Top rated" has something to show for
     itself without expanding the card. No score means no chip, never a dash. */
  function scoreBits(film) {
    var bits = [];
    if (film[10] > 0) {
      bits.push('<span class="mscore ms-imdb">IMDb ' + film[10].toFixed(1) + '</span>');
    }
    if (film[11] != null) {
      bits.push('<span class="mscore ms-rt">RT ' + film[11] + '%</span>');
    }
    if (film[12] > 0) {
      bits.push('<span class="mscore ms-mc">MC ' + film[12] + '</span>');
    }
    return bits;
  }

  /* Popularity badges: the build's top five and this week's openings, both
     precomputed at export time. A film can carry neither, one, or both. */
  function filmBadges(film) {
    var html = '';
    var rank = S.trending[film[0]];
    if (rank && rank <= 5) {
      html += '<span class="pbadge pbadge-trending">Trending #' + rank + '</span>';
    }
    if (S.fresh.indexOf(film[0]) >= 0) {
      html += '<span class="pbadge pbadge-new">New</span>';
    }
    return html ? '<span class="pbadges">' + html + '</span>' : '';
  }

  /* The meta line: score chips, the place block (distance then the car/PT pair),
     then escaped text. A null film (a cinema card) has no score chips. */
  function metaLine(film, meta, near, metaHtml) {
    var bits = film ? scoreBits(film) : [];
    var sep = ' <span class="msep">\u00b7</span> ';
    var html = bits.join(sep);
    if (near && near.km != null) {
      html += (html ? sep : '') + '<span class="mrest">' +
        esc(fmtKm(near.km)) + ' ' + travelBits(near.km, near.idx) + '</span>';
    }
    if (metaHtml) {
      html += (html ? sep : '') + '<span class="mrest">' + metaHtml + '</span>';
    } else if (meta) {
      html += (html ? sep : '') + '<span class="mrest">' + esc(meta) + '</span>';
    }
    return '<p class="film-meta">' + html + '</p>';
  }

  /* Ratings, when the build had them. Film row: [.., imdb_id, imdb, rt, mc,
     rt_url, mc_url]. No score means no chip — never a dash or a zero. */
  function scoreChips(film) {
    var chips = '';
    if (film[10] > 0) {
      chips += '<a class="score score-imdb" href="https://www.imdb.com/title/' +
        encodeURIComponent(film[9]) + '/" target="_blank" rel="noopener noreferrer"' +
        ' aria-label="IMDb rating ' + film[10] + ' out of 10 (opens IMDb)">' +
        '<span class="score-src">IMDb</span><span class="score-val">' +
        film[10].toFixed(1) + '</span></a>';
    }
    if (film[11] != null) {
      var rtHref = film[13] || ('https://www.rottentomatoes.com/search?search=' +
        encodeURIComponent(film[1]));
      chips += '<a class="score score-rt" href="' + esc(safeHref(rtHref)) +
        '" target="_blank" rel="noopener noreferrer"' +
        ' aria-label="Rotten Tomatoes ' + film[11] + ' percent (opens Rotten Tomatoes)">' +
        '<span class="score-src">Tomatometer</span><span class="score-val">' +
        film[11] + '%</span></a>';
    }
    if (film[12] > 0) {
      var mcHref = film[14] || ('https://www.metacritic.com/search/' +
        encodeURIComponent(film[1]) + '/');
      chips += '<a class="score score-mc" href="' + esc(safeHref(mcHref)) +
        '" target="_blank" rel="noopener noreferrer"' +
        ' aria-label="Metascore ' + film[12] + ' out of 100 (opens Metacritic)">' +
        '<span class="score-src">Metascore</span><span class="score-val">' +
        film[12] + '</span></a>';
    }
    return chips ? '<div class="scores">' + chips + '</div>' : '';
  }

  /* Venue actions are icon buttons: directions, tickets, website and phone.
     The icon is decorative; the accessible name carries the action and venue.
     Cinema row: [name, chain, suburb, address, website, tags, lat, lon, phone,
     booking_url]. */
  var VENUE_ICONS = {
    map: '<path d="M10 18.2s6.1-5.3 6.1-9.6a6.1 6.1 0 1 0-12.2 0c0 4.3 6.1 9.6 6.1 9.6Z"' +
      ' fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>' +
      '<circle cx="10" cy="8.4" r="2.2" fill="currentColor"/>',
    ticket: '<path d="M3.5 6.5h13v2.4a2 2 0 0 0 0 3.8v2.4h-13v-2.4a2 2 0 0 0 0-3.8V6.5Z"' +
      ' fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>' +
      '<path d="M11.9 8.5v1.1M11.9 11.6v1.1" stroke="currentColor"' +
      ' stroke-width="1.5" stroke-linecap="round"/>',
    globe: '<circle cx="10" cy="10" r="7" fill="none" stroke="currentColor"' +
      ' stroke-width="1.6"/><path d="M3 10h14M10 3c2 2 3 4.4 3 7s-1 5-3 7c-2-2-3-4.4-3-7s1-5 3-7Z"' +
      ' fill="none" stroke="currentColor" stroke-width="1.4"/>',
    phone: '<path d="M7.1 3.4 4.3 4.9c-.7.4-1 1.2-.8 1.9a16 16 0 0 0 9.7 9.7c.7.2 1.5-.1' +
      ' 1.9-.8l1.5-2.8-3.7-2.4-1.3 1.6a11.4 11.4 0 0 1-4.4-4.4l1.6-1.3-2.5-3Z"' +
      ' fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>'
  };

  function venueIcon(name) {
    return '<svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">' +
      VENUE_ICONS[name] + '</svg>';
  }

  /* Car profile and tram front, 20x20 like the venue icons, drawn at 12 px with
     2-unit strokes and paint on one <g>. aria-hidden: the words name the mode. */
  var TRAVEL_ICONS = {
    car: '<g fill="none" stroke="currentColor" stroke-width="2"' +
      ' stroke-linejoin="round" stroke-linecap="round">' +
      '<path d="M4.2 13.4V11l1.8-4.3a1.9 1.9 0 0 1 1.8-1.3h4.4a1.9 1.9 0 0 1 1.8 1.3' +
      'L15.8 11v2.4M4.6 11.2h10.8"/>' +
      '<circle cx="7" cy="14.6" r="1.7"/><circle cx="13" cy="14.6" r="1.7"/></g>',
    pt: '<g fill="none" stroke="currentColor" stroke-width="2"' +
      ' stroke-linejoin="round" stroke-linecap="round">' +
      '<rect x="4.6" y="3.8" width="10.8" height="11" rx="2.2"/>' +
      '<path d="M8 3.8V1.8M12 3.8V1.8M6.6 17l1.4-2.2M13.4 17l-1.4-2.2"/></g>' +
      '<path d="M8 6.6h4v2.8H8z" fill="currentColor"/>' +
      '<circle cx="8" cy="12.2" r="1.1" fill="currentColor"/>' +
      '<circle cx="12" cy="12.2" r="1.1" fill="currentColor"/>'
  };

  function travelIcon(mode) {
    return '<svg class="travel-icon" viewBox="0 0 20 20" aria-hidden="true"' +
      ' focusable="false">' + TRAVEL_ICONS[mode] + '</svg>';
  }

  function venueLink(href, label, iconName, external) {
    var attrs = ' title="' + esc(label) + '" aria-label="' + esc(label) + '"';
    if (!external) {
      var tel = String(href || '').replace(/[^\d+]/g, '');
      if (!tel) return '';
      // Keep the phone as a literal tel: href; safeHref is for http(s) only.
      return '<a class="venue-link" href="tel:' + esc(tel) + '"' + attrs + '>' +
        venueIcon(iconName) + '</a>';
    }
    if (!safeHref(href)) return '';
    return '<a class="venue-link" href="' + esc(safeHref(href)) + '"' +
      ' target="_blank" rel="noopener noreferrer"' + attrs + '>' +
      venueIcon(iconName) + '</a>';
  }

  function venueActions(cinemaIdx) {
    var c = S.cinemas[cinemaIdx];
    if (!c) return '';
    var name = c[0], address = c[3] || '', website = c[4] || '';
    var lat = c[6], lon = c[7], phone = c[8] || '', booking = c[9] || '';
    var links = '';
    var maps = '';
    if (lat != null && lon != null) {
      maps = 'https://www.google.com/maps/search/?api=1&query=' + lat + '%2C' + lon;
    } else if (address) {
      maps = 'https://www.google.com/maps/search/?api=1&query=' +
        encodeURIComponent(name + ', ' + address);
    }
    if (maps) {
      links += venueLink(safeHref(maps), 'Directions to ' + name, 'map', true);
    }
    if (booking) {
      links += venueLink(safeHref(booking), 'Buy tickets at ' + name, 'ticket', true);
    }
    if (website) {
      links += venueLink(safeHref(website), 'Website for ' + name, 'globe', true);
    }
    if (phone) {
      links += venueLink('tel:' + phone.replace(/[^\d+]/g, ''),
        'Call ' + name + ' on ' + prettyPhone(phone), 'phone', false);
    }
    return links ? '<span class="venue-links">' + links + '</span>' : '';
  }

  /* Venue names already carry the brand ("Hoyts Frankston"), and the row then
     repeated the suburb beside them ("… · Frankston"). Display splits the
     chain prefix off so the brand leads and the branch reads quieter, and the
     suburb is only shown when the name does not already say it. The stored
     name stays whole: labels, Maps links and sort keys keep the full name. */
  function venueBranch(c) {
    var name = c[0] || '', chain = c[1] || '';
    if (!chain || name.toLowerCase().indexOf(chain.toLowerCase() + ' ') !== 0) {
      return '';
    }
    var rest = name.slice(chain.length + 1);
    /* "ACMI (Australia Centre for the Moving Image)" is an expansion, not a
       branch, so a remainder that does not start with a word is not split. */
    return /^[A-Za-z0-9]/.test(rest) ? rest : '';
  }

  function venueNameHtml(c) {
    var branch = venueBranch(c);
    if (!branch) return esc(c[0]);
    return '<span class="vn-brand">' +
      esc(c[0].slice(0, c[0].length - branch.length - 1)) + '</span> ' +
      '<span class="vn-branch">' + esc(branch) + '</span>';
  }

  /* A venue name wherever it reads as a label opens that venue's own page. */
  function venueLinkHtml(c) {
    return '<a class="venue-name-link" href="#/cinema/' + encodeURIComponent(c[0]) +
      '" aria-label="' + esc('Open the cinema page for ' + c[0]) + '">' +
      venueNameHtml(c) + '</a>';
  }

  function suburbInName(c) {
    var sub = (c[2] || '').toLowerCase();
    return !!sub && (' ' + (c[0] || '').toLowerCase() + ' ')
      .indexOf(' ' + sub + ' ') >= 0;
  }

  /* Seating features are derived at build time from published session formats,
     attributes and the seat types in any live seat map for the cinema. Venues
     that publish none are shown as unknown, never guessed. */
  function seatingFeatures(cinemaIdx) {
    var data = S.seating;
    var idxs = (data && data.cinemas) ? data.cinemas[cinemaIdx] : null;
    if (!idxs || !idxs.length || !data.features) return [];
    var out = [];
    for (var k = 0; k < idxs.length; k++) {
      var f = data.features[idxs[k]];
      if (Array.isArray(f) && f.length >= 3 && f[1]) out.push(f);
    }
    return out;
  }

  function seatingTagsHtml(cinemaIdx, withMap) {
    var feats = seatingFeatures(cinemaIdx), html = '';
    for (var k = 0; k < feats.length; k++) {
      var kind = /^(premium|seating|special|access)$/.test(feats[k][2]) ? feats[k][2] : 'other';
      html += '<span class="seat-tag seat-tag-' + kind + '">' + esc(feats[k][1]) + '</span>';
    }
    if (withMap && S.mapCinemas && S.mapCinemas.has(cinemaIdx)) {
      html += '<span class="seat-tag seat-tag-map">Live seat map</span>';
    }
    if (!html) html = '<span class="seat-none">No seating details published</span>';
    return html;
  }

  function seatingLine(cinemaIdx, withMap) {
    return '<p class="cine-seating"><span class="cine-seating-label">Seating</span>' +
      '<span class="seat-tags">' + seatingTagsHtml(cinemaIdx, withMap) + '</span></p>';
  }

  function venueSeating(cinemaIdx) {
    return '<div class="cinema-seating">' +
      '<span class="cinema-seating-label">Seating</span>' +
      '<span class="seat-tags">' + seatingTagsHtml(cinemaIdx, true) + '</span></div>' +
      '<p class="cinema-seating-note">Derived from published session formats, ' +
      'attributes and seat maps.</p>';
  }

  /* The street address is useful once, on the day-by-cinema card, and noise
     when a film page repeats the same venue for every date. */
  function venueMeta(cinemaIdx, withAddress) {
    var c = S.cinemas[cinemaIdx];
    if (!c) return '';
    var links = venueActions(cinemaIdx);
    if (!withAddress || !c[3]) return links;
    return '<div class="venue-meta">' +
      '<span class="venue-addr">' + esc(c[3]) + '</span>' + links + '</div>';
  }

  function prettyPhone(p) {
    var d = String(p || '').replace(/[^\d+]/g, '');
    if (/^0\d{9}$/.test(d)) return d.slice(0, 2) + ' ' + d.slice(2, 6) + ' ' + d.slice(6);
    if (/^1300\d{6}$/.test(d)) return d.slice(0, 4) + ' ' + d.slice(4, 7) + ' ' + d.slice(7);
    if (/^13\d{4}$/.test(d)) return d.slice(0, 2) + ' ' + d.slice(2, 4) + ' ' + d.slice(4);
    return p;
  }

  /* Earliest session on the absolute timeline, used to order venues by the
     next time a film actually screens (the film-page default). */
  function firstSessionKey(rows) {
    var best = Infinity;
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var key = S.rowDate[r] * 1440 + S.rowMinute[r];
      if (key < best) best = key;
    }
    return best;
  }

  /* Order a film's venues by the chosen film-page sort: soonest session on
     the absolute timeline, nearest, or soonest leave-by for car/PT. IMAX
     filter lead-first still applies before the chosen mode. */
  function orderFilmVenues(order, byVenue) {
    var mode = S.filmSort;
    if (sortNeedsPlace(mode) && !S.place) mode = 'soonest';
    var lead = imaxLeadCinema();
    order.sort(function (a, b) {
      var leadCmp = leadFirst(lead, a, b);
      if (leadCmp) return leadCmp;
      var byName = S.cinemas[a][0].localeCompare(S.cinemas[b][0]);
      var tie = function () {
        return firstSessionKey(byVenue.get(a)) - firstSessionKey(byVenue.get(b)) || byName;
      };
      if (mode === 'near') {
        var da = kmTo(a), db = kmTo(b);
        if (da != null || db != null) {
          return (da == null ? Infinity : da) - (db == null ? Infinity : db) || tie();
        }
      }
      if (mode === 'car' || mode === 'pt') {
        return byLeave(byVenue.get(a), byVenue.get(b), mode, tie);
      }
      return tie();
    });
    return order;
  }

  function venueBlocks(rows) {
    var byVenue = new Map();
    for (var i = 0; i < rows.length; i++) {
      var c = S.rowCinema[rows[i]];
      var g = byVenue.get(c);
      if (!g) byVenue.set(c, g = []);
      g.push(rows[i]);
    }
    var order = orderFilmVenues(Array.from(byVenue.keys()), byVenue);

    var html = '';
    for (var k = 0; k < order.length; k++) {
      var cinema = S.cinemas[order[k]];
      var times = byVenue.get(order[k]).slice().sort(function (a, b) {
        return S.rowMinute[a] - S.rowMinute[b];
      });
      var nearKm = S.place ? kmTo(order[k]) : null;
      html += '<div class="venue">' +
        '<div class="venue-head"><span class="venue-name">' + venueLinkHtml(cinema) + '</span>' +
        (cinema[2] && !suburbInName(cinema)
          ? '<span class="venue-sub">' + esc(cinema[2]) + '</span>' : '') +
        venueActions(order[k]) +
        (nearKm != null
          ? '<span class="venue-dist">' + esc(fmtKm(nearKm)) + ' ' +
            travelBits(nearKm, order[k]) + '</span>'
          : '') +
        '</div>' +
        '<div class="sessions">' + sessions(times) + '</div></div>';
    }
    return html;
  }

  /* Compact format label for availability cues and badges: the source format
     when present (IMAX, IMAX 3D, 35mm, Vmax...), otherwise IMAX if a screen
     names it, otherwise Standard. Makes every scarce-seat cue name its format. */
  function sessionFormatText(r) {
    var fmt = S.bundle.formats[S.rowFormat[r]] || '';
    if (fmt) return fmt;
    var notes = sessionNotes(r);
    for (var i = 0; i < notes.length; i++) {
      if (/\bimax\b/i.test(notes[i])) return 'IMAX';
    }
    return 'Standard';
  }

  /* Format, accessibility badges and screen name, deduplicated: sources repeat
     themselves ("IMAX 3D" as format and "3D" as an attribute). */
  function sessionNotes(r) {
    var notes = [];
    var seen = Object.create(null);
    function add(text) {
      if (!text) return;
      var key = text.toLowerCase();
      if (seen[key]) return;
      seen[key] = 1;
      notes.push(text);
    }
    add(S.bundle.formats[S.rowFormat[r]]);
    var attrs = S.bundle.attrs[S.rowAttr[r]];
    if (attrs) {
      for (var a = 0; a < attrs.length; a++) {
        if (attrs[a] !== 'NFT') add(attrs[a]);
      }
    }
    add(S.bundle.screens[S.rowScreen[r]]);
    return notes;
  }

  /* One row per session, so a venue with six times reads as a timetable rather
     than a pile of pills. The time cell is the ticket link and carries a
     visible "Tickets" cue; sold-out and no-URL rows are static. */
  function sessionTableCaption(rows) {
    if (!rows.length) return 'Session times';
    var cinema = S.rowCinema[rows[0]], date = S.rowDate[rows[0]];
    for (var i = 1; i < rows.length; i++) {
      if (S.rowCinema[rows[i]] !== cinema || S.rowDate[rows[i]] !== date) {
        return 'Session times';
      }
    }
    var name = S.cinemas[cinema] ? S.cinemas[cinema][0] : '';
    return 'Sessions at ' + name + ' on ' + longDay(S.bundle.dates[date]);
  }

  function availabilityOf(row) {
    var slot = S.rowAvail ? S.rowAvail[row] : -1;
    var table = S.availability && S.availability.rows;
    if (slot < 0 || !table || !table[slot]) return null;
    return table[slot];
  }

  var SEAT_TYPE_NAMES = {
    s: 'Standard', r: 'Recliner', p: 'Premium', b: 'Daybed',
    d: 'DBOX', w: 'Wheelchair space', c: 'Companion seat', g: 'Other seat'
  };
  var SEAT_TYPE_ORDER = ['s', 'r', 'p', 'b', 'd', 'w', 'c', 'g'];
  var SEAT_STATUS_NAMES = { '1': 'available', '2': 'partly available', '0': 'unavailable' };

  function seatMapOf(row) {
    var idx = S.rowMapLayout ? S.rowMapLayout[row] : -1;
    var layouts = S.seatMaps ? S.seatMaps.layouts : null;
    var status = S.rowMapStatus ? S.rowMapStatus[row] : null;
    if (idx < 0 || !layouts || !layouts[idx] || typeof status !== 'string') return null;
    return { layout: layouts[idx], status: status };
  }

  function seatTypeName(code) {
    return SEAT_TYPE_NAMES[code] || 'Other seat';
  }

  /* A compact seat map: row labels on the left, one square per seat. The whole
     grid is exposed as one labelled image, with one extra tab stop when it
     scrolls horizontally; seat titles give mouse-hover detail without adding
     hundreds of tab stops. */
  function seatMapHtml(row) {
    var map = seatMapOf(row);
    if (!map) return '';
    var layoutRows = map.layout.rows || [];
    var status = map.status;
    var counts = {};
    var opened = 0, gone = 0, partial = 0, seats = 0, pos = 0;
    var body = '';
    for (var i = 0; i < layoutRows.length; i++) {
      var label = layoutRows[i][0] || '';
      var cells = layoutRows[i][1] || '';
      var states = status.slice(pos, pos + cells.length);
      pos += cells.length;
      var line = '<div class="seat-map-line"><span class="seat-map-label" aria-hidden="true">' +
        (label ? esc(label) : '&nbsp;') + '</span><span class="seat-map-seats">';
      for (var j = 0; j < cells.length; j++) {
        var code = cells.charAt(j);
        var st = states.charAt(j) || '.';
        if (code === '.' || st === '.') {
          line += '<span class="seat seat-gap" aria-hidden="true"></span>';
          continue;
        }
        var type = SEAT_TYPE_NAMES[code] ? code : 'g';
        var stateClass = st === '1' ? 'is-open' : (st === '2' ? 'is-part' : 'is-gone');
        if (st === '1') opened++;
        else if (st === '2') partial++;
        else gone++;
        seats++;
        counts[type] = (counts[type] || 0) + 1;
        var title = 'Row ' + (label || '?') + ': ' + seatTypeName(type) + ', ' +
          (SEAT_STATUS_NAMES[st] || 'unavailable');
        line += '<span class="seat seat-' + type + ' ' + stateClass +
          '" aria-hidden="true" title="' + esc(title) + '"></span>';
      }
      body += line + '</span></div>';
    }
    var venue = S.cinemas[S.rowCinema[row]] ? S.cinemas[S.rowCinema[row]][0] : '';
    var summary = 'Seat map' + (venue ? ' at ' + venue : '') + ': ' + seats + ' seats, ' +
      opened + ' available, ' + gone + ' unavailable' +
      (partial ? ', ' + partial + ' partly available' : '') + '.';
    var maxCells = 0;
    for (var m = 0; m < layoutRows.length; m++) {
      var width = (layoutRows[m][1] || '').length;
      if (width > maxCells) maxCells = width;
    }
    var scrollable = maxCells > 21 ? ' tabindex="0"' : '';
    var typeLegend = '';
    for (var k = 0; k < SEAT_TYPE_ORDER.length; k++) {
      var typeCode = SEAT_TYPE_ORDER[k];
      if (!counts[typeCode]) continue;
      typeLegend += '<span class="seat-key"><span class="seat seat-' + typeCode +
        ' is-open" aria-hidden="true"></span>' + esc(seatTypeName(typeCode)) + '</span>';
    }
    var statusLegend =
      '<span class="seat-key"><span class="seat seat-s is-open" aria-hidden="true"></span>Available</span>' +
      '<span class="seat-key"><span class="seat seat-s is-gone" aria-hidden="true"></span>Unavailable</span>';
    if (partial) {
      statusLegend += '<span class="seat-key"><span class="seat seat-b is-part" aria-hidden="true"></span>Partly available</span>';
    }
    return '<div class="seat-map">' +
      '<p class="seat-map-counts">' + seats + ' seats \u00b7 ' + opened + ' available' +
      (partial ? ' \u00b7 ' + partial + ' partly available' : '') +
      ' \u00b7 ' + gone + ' unavailable</p>' +
      '<div class="seat-map-scroll" role="img"' + scrollable + ' aria-label="' + esc(summary) + '">' +
      body + '</div>' +
      '<div class="seat-map-legend" aria-label="Seat map key">' + typeLegend +
      '<span class="seat-map-divider" aria-hidden="true"></span>' + statusLegend + '</div>' +
      '</div>';
  }

  function onSeatMap(event) {
    var btn = event.target && event.target.closest
      ? event.target.closest('button[data-seat-map]') : null;
    if (!btn) return;
    var row = Number(btn.getAttribute('data-seat-map'));
    var panel = document.getElementById(btn.getAttribute('aria-controls'));
    if (!panel || !isFinite(row)) return;
    var open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    panel.hidden = !open;
    if (open) {
      var cell = panel.querySelector('td');
      if (cell && cell.getAttribute('data-rendered') !== '1') {
        cell.innerHTML = seatMapHtml(row);
        cell.setAttribute('data-rendered', '1');
      }
    }
  }

  function premiumSeatsText(av) {
    if (!av || av.length < 3 || av[2] == null) return '';
    return av[2] + ' premium seat' + (av[2] === 1 ? '' : 's') + ' left';
  }

  function availabilityText(av) {
    if (!av) return '';
    var text = '';
    if (av[0] === 1) {
      text = av[1] != null
        ? 'Only ' + av[1] + ' seat' + (av[1] === 1 ? '' : 's') + ' left'
        : 'Limited seats left';
    } else if (av[0] === 2) text = 'Only front-row seats left';
    else if (av[0] === 3) text = 'Sold out';
    else if (av[0] === 4) text = 'Only accessible seats left';
    var premium = av[0] === 3 ? '' : premiumSeatsText(av);
    if (!premium) return text;
    return text ? text + ' \u00b7 ' + premium : premium;
  }

  function availabilityTag(av, row) {
    var text = availabilityText(av);
    if (!text) return '';
    var extra = av[0] === 2 ? ' is-front' : (av[0] === 4 ? ' is-access' : '');
    var fmt = row != null ? sessionFormatText(row) : '';
    var prefix = '';
    if (fmt) {
      var imax = /\bimax\b/i.test(fmt);
      prefix = '<span class="st-avail-fmt' + (imax ? ' is-imax' : '') + '">' +
        esc(fmt) + '</span> \u00b7 ';
    }
    return '<span class="st-avail' + extra + '">' + prefix + esc(text) + '</span>';
  }

  function sessions(rows) {
    var html = '<table class="session-table">' +
      '<caption class="sr-only">' + esc(sessionTableCaption(rows)) + '</caption>' +
      '<thead><tr><th scope="col">Time</th>' +
      '<th scope="col">Format &amp; screen</th></tr></thead><tbody>';
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var minute = S.rowMinute[r];
      var past = isPast(r);
      var av = availabilityOf(r);
      var sold = !past && (S.rowSold[r] === 1 || !!(av && av[0] === 3));
      var soon = !past && isTooSoon(r);
      var notes = sessionNotes(r);
      var map = seatMapOf(r);
      var url = !past && S.rowUrl[r] >= 0 ? safeHref(S.bundle.urls[S.rowUrl[r]]) : '';
      var cinema = S.cinemas[S.rowCinema[r]];
      var iso = S.bundle.dates[S.rowDate[r]];
      var notesHtml = notes.length ? esc(notes.join(' \u00b7 ')) : '';
      if (map) {
        notesHtml += (notesHtml ? ' ' : '') +
          '<button type="button" class="st-map-btn" data-seat-map="' + r +
          '" aria-expanded="false" aria-controls="seat-map-' + r +
          '" aria-label="Seat map for ' + esc(clock(minute)) + ' at ' + esc(cinema[0]) +
          ', ' + esc(longDay(iso)) + '">Seat map</button>';
      }
      var availNote = !past && !sold && av && (av[0] !== 0 || premiumSeatsText(av))
        ? availabilityTag(av, r) : '';
      var cue;
      if (past) cue = '<span class="st-note">Past</span>';
      else if (sold) cue = '<span class="sold-tag">Sold out</span>';
      else if (url) {
        // Glyph only: the time itself is underlined, and the link's
        // accessible name carries the "Tickets for ..." action.
        cue = '<span class="st-buy">' + venueIcon('ticket') + '</span>' + availNote;
      } else {
        cue = '<span class="st-note">At venue</span>' + availNote;
      }

      var cell;
      if (url && !sold) {
        cell = '<a class="session' + (soon ? ' is-soon' : '') + '" href="' +
          esc(safeHref(url)) +
          '" target="_blank" rel="noopener noreferrer" title="Buy tickets for ' +
          esc(clock(minute)) + ' at ' + esc(cinema[0]) + '" aria-label="Tickets for ' +
          esc(clock(minute)) + ' at ' + esc(cinema[0]) + ', ' + esc(longDay(iso)) +
          (availNote ? ', ' + esc(sessionFormatText(r)) + ' \u00b7 ' +
            esc(availabilityText(av)) : '') + '">' +
          '<span class="time">' + clock(minute) + '</span>' + cue + '</a>';
      } else {
        cell = '<span class="session' + (sold ? ' is-sold' : ' is-static') +
          (soon ? ' is-soon' : '') + (past ? ' is-past' : '') + '">' +
          '<span class="time">' + clock(minute) + '</span>' + cue + '</span>';
      }

      html += '<tr><td class="st-when">' + cell + '</td>' +
        '<td class="st-notes">' + notesHtml +
        '</td></tr>';
      if (map) {
        html += '<tr class="st-map-row" id="seat-map-' + r + '" hidden>' +
          '<td colspan="2"></td></tr>';
      }
    }
    return html + '</tbody></table>';
  }

  /* Film groups are built lazily as native <details> disclosures. Summaries
     stay text-only and each opened body is produced by a semantic callback
     held in D.filmSchedule, never in HTML or inline JS. */
  function lazyShellHtml(className, attrs, key, open, summaryHtml, bodyClass) {
    return '<details class="' + className + '" data-lazy-key="' + esc(key) + '"' +
      (attrs || '') + (open ? ' open' : '') + '>' +
      '<summary class="time-head">' + summaryHtml + '</summary>' +
      '<div class="' + bodyClass + '" data-lazy-body></div></details>';
  }

  function lazyBodyOf(details) {
    for (var i = 0; i < details.children.length; i++) {
      if (details.children[i].hasAttribute('data-lazy-body')) return details.children[i];
    }
    return null;
  }

  function filmVenueRenderer(rows) {
    return function () { return venueBlocks(rows); };
  }

  function filmSessionsRenderer(rows) {
    return function () { return sessions(rows); };
  }

  function renderLazyGroup(details) {
    var schedule = D.filmSchedule;
    if (!schedule || !details || !details.getAttribute) return;
    var key = details.getAttribute('data-lazy-key');
    if (!key) return;
    var body = lazyBodyOf(details);
    if (!body) return;
    if (details.open) {
      schedule.open[key] = true;
      if (body.getAttribute('data-rendered') === '1') return;
      var renderer = schedule.renderers[key];
      if (!renderer) return;
      body.innerHTML = renderer();
      body.setAttribute('data-rendered', '1');
      hydrateLazyOpen(body);
    } else {
      delete schedule.open[key];
      if (body.getAttribute('data-rendered') !== '1' && !body.firstChild) return;
      body.innerHTML = '';
      body.removeAttribute('data-rendered');
    }
  }

  function hydrateLazyOpen(container) {
    var schedule = D.filmSchedule;
    if (!schedule || !container) return;
    var openGroups = container.querySelectorAll('details[data-lazy-key][open]');
    for (var i = 0; i < openGroups.length; i++) renderLazyGroup(openGroups[i]);
  }

  function onFilmToggle(event) {
    var details = event.target;
    if (!details || !details.getAttribute || !details.getAttribute('data-lazy-key')) return;
    var schedule = D.filmSchedule;
    if (!schedule || !schedule.ready) return;
    if (details.isConnected === false) return;
    renderLazyGroup(details);
  }

  function renderFilm(main, key, scopeSlug, includeHistory) {
    D.filmSchedule = null;
    var filmIdx = -1;
    for (var i = 0; i < S.films.length; i++) {
      if (S.films[i][0] === key) { filmIdx = i; break; }
    }
    if (filmIdx < 0) {
      main.innerHTML = '<div class="empty"><h1>Film not found</h1>' +
        '<p>That film is not in this build. <a href="#/">Back to today</a>.</p></div>';
      document.title = 'Film not found — cinemelb';
      return;
    }

    var film = S.films[filmIdx];
    var schedule = {
      key: film[0] + '|' + S.filmGroup + '|' + (scopeSlug || '') + '|' +
        (includeHistory ? 'history' : 'ready'),
      renderers: Object.create(null),
      open: Object.create(null),
      ready: false
    };
    D.filmSchedule = schedule;
    var scope = bucketBySlug(scopeSlug);
    var scopeHref = '#/film/' + encodeURIComponent(film[0]);
    // "Late night" on the day page is a section, not a filter. Carry that
    // range in the route so the film page lists what the card just listed;
    // the ordinary filter bar still applies on top, and leaving the scope is
    // one explicit, reversible link.
    var allRows = S.byFilm.get(filmIdx) || [];
    var future = [];
    var pastRows = [];
    for (var a = 0; a < allRows.length; a++) {
      if (isPast(allRows[a])) pastRows.push(allRows[a]);
      else future.push(allRows[a]);
    }
    var scopedRows = scope ? future.filter(function (r) { return inBucket(r, scope); })
                           : future;
    var rows = scopedRows.filter(function (r) { return rowPasses(r); });

    var byDate = new Map();
    for (var j = 0; j < rows.length; j++) {
      var d = S.rowDate[rows[j]];
      var g = byDate.get(d);
      if (!g) byDate.set(d, g = []);
      g.push(rows[j]);
    }
    var dayOrder = Array.from(byDate.keys()).sort(function (a, b) { return a - b; });

    var pastByDate = new Map();
    for (var pj = 0; pj < pastRows.length; pj++) {
      var pd = S.rowDate[pastRows[pj]];
      var pg = pastByDate.get(pd);
      if (!pg) pastByDate.set(pd, pg = []);
      pg.push(pastRows[pj]);
    }
    var pastDayOrder = Array.from(pastByDate.keys()).sort(function (a, b) { return a - b; });
    var showPast = pastRows.length > 0 && (includeHistory || !future.length);

    // Hero facts. The travel chunk is HTML (it carries the two mode icons), so
    // the parts are assembled as HTML and the plain facts are escaped one by
    // one rather than escaping the joined string.
    var facts = [];
    if (S.place) {
      var near = nearestOf(rows);
      if (near) {
        facts.push('<span class="mrest">' + esc(fmtKm(near.km)) + ' away ' +
          travelBits(near.km, near.idx) + '</span>');
      }
    }
    if (film[2]) facts.push(esc(film[2]));
    if (film[3]) facts.push(esc(film[3]));
    if (film[4]) facts.push(esc(film[4] + ' min'));
    if (film[5] && film[5].length) facts.push(esc(film[5].join(', ')));

    var poster = posterTile(film, 'poster-lg');

    var html = '<div class="film-hero">' + poster +
      '<div class="hero-main"><h1>' + esc(film[1]) + '</h1>' +
      filmBadges(film) +
      (facts.length ? '<p class="film-meta">' +
        facts.join(' <span class="msep">\u00b7</span> ') + '</p>' : '') +
      scoreChips(film) +
      (film[7] ? '<p class="synopsis">' + esc(film[7]) + '</p>' : '') +
      (film[8] ? '<p><a class="trailer" href="' + esc(safeHref(film[8])) +
        '" target="_blank" rel="noopener noreferrer">Watch trailer</a></p>' : '') +
      '</div></div>';

    if (!dayOrder.length && future.length) {
      var body;
      if (scope && !scopedRows.length) {
        body = '<h2>No ' + esc(scope.name) + ' sessions</h2>' +
          '<p>This film has no sessions in that part of the day. ' +
          '<a href="' + scopeHref + '">Show all times</a>.</p>';
      } else {
        body = '<h2>No sessions match those filters</h2><p>' + scopedRows.length +
          ' upcoming session' + (scopedRows.length === 1 ? '' : 's') +
          ' hidden by the current filters. ' +
          '<button type="button" class="btn" data-clear>Clear filters</button>' +
          (scope ? ' or <a href="' + scopeHref + '">show all times</a>' : '') +
          '</p>';
      }
      html += '<div class="empty">' + body + '</div>';
    } else if (!dayOrder.length && !showPast) {
      html += '<div class="empty"><h2>No sessions left</h2>' +
        '<p>This film has no upcoming screenings in this build.</p></div>';
    }

    if (dayOrder.length) {
      html += '<div class="section-head"><h2>' +
        (scope ? esc(scope.name) + ' sessions' : 'All sessions') + '</h2>' +
        '<span class="count" aria-live="polite">' +
        rows.length + ' across ' + dayOrder.length + ' day' +
        (dayOrder.length === 1 ? '' : 's') + '</span>' +
        (scope ? '<a class="chip chip-clear scope-clear" href="' + scopeHref +
          '">Show all times</a>' : '') +
        viewBar('film') + '</div>';

      if (S.filmGroup === 'cinema') html += filmByCinema(rows, schedule);
      else if (S.filmGroup === 'time') html += filmByTime(rows, schedule);
      else html += filmByDay(rows, byDate, dayOrder, schedule, false);
    }

    if (showPast) {
      html += '<div class="section-head history-head"><h2>Past screenings</h2>' +
        '<span class="count">' + pastRows.length + ' past screening' +
        (pastRows.length === 1 ? '' : 's') + ' across ' + pastDayOrder.length +
        ' day' + (pastDayOrder.length === 1 ? '' : 's') + '</span></div>' +
        '<p class="history-note">Historical screenings shown for reference. ' +
        'Tickets are closed.</p>' +
        filmByDay(pastRows, pastByDate, pastDayOrder, schedule, true);
    }

    main.innerHTML = html;
    hydrateLazyOpen(main);
    schedule.ready = true;
    document.title = film[1] + ' — cinemelb';
  }

  function filmByDay(rows, byDate, dayOrder, schedule, historyMode) {
    var html = '';
    var singleDay = dayOrder.length === 1;
    var prefix = historyMode ? 'past' : 'future';
    for (var k = 0; k < dayOrder.length; k++) {
      var di = dayOrder[k];
      var iso = S.bundle.dates[di];
      var rel = relative(iso);
      var dayRows = byDate.get(di);
      var key = 'day:' + prefix + ':' + di;
      schedule.renderers[key] = filmVenueRenderer(dayRows);
      var summary = esc(longDay(iso)) +
        (rel ? ' <span class="badge">' + esc(rel) + '</span>' : '') +
        '<span class="count">' + dayRows.length + ' session' +
        (dayRows.length === 1 ? '' : 's') + '</span>';
      html += lazyShellHtml('day-block', ' data-film-day="' + di + '"',
        key, singleDay, summary, 'day-sub');
    }
    return html;
  }

  function cinemaDayShells(cinemaIdx, byDate, days, schedule) {
    var html = '';
    var singleDay = days.length === 1;
    for (var dd = 0; dd < days.length; dd++) {
      var di = days[dd];
      var dayRows = byDate.get(di);
      var iso = S.bundle.dates[di];
      var key = 'cinema:' + cinemaIdx + ':day:' + di;
      schedule.renderers[key] = filmSessionsRenderer(dayRows);
      var summary = esc(shortDay(iso)) + '<span class="count">' + dayRows.length +
        ' session' + (dayRows.length === 1 ? '' : 's') + '</span>';
      html += '<div class="day-sub">' +
        lazyShellHtml('cinema-day', ' data-film-day="' + di + '"',
          key, singleDay, summary, 'sessions') + '</div>';
    }
    return html;
  }

  /* Cinema first, then the days it runs on: "where can I see this, and when". */
  function filmByCinema(rows, schedule) {
    var byCinema = new Map();
    for (var i = 0; i < rows.length; i++) {
      var c = S.rowCinema[rows[i]];
      var g = byCinema.get(c);
      if (!g) byCinema.set(c, g = []);
      g.push(rows[i]);
    }
    var order = orderFilmVenues(Array.from(byCinema.keys()), byCinema);

    var singleCinema = order.length === 1;
    var html = '';
    for (var k = 0; k < order.length; k++) {
      var cinemaIdx = order[k];
      var cinema = S.cinemas[cinemaIdx];
      var nearKm = S.place ? kmTo(cinemaIdx) : null;
      var byDate = new Map();
      var list = byCinema.get(cinemaIdx);
      for (var j = 0; j < list.length; j++) {
        var d = S.rowDate[list[j]];
        var dayGroup = byDate.get(d);
        if (!dayGroup) byDate.set(d, dayGroup = []);
        dayGroup.push(list[j]);
      }
      var days = Array.from(byDate.keys()).sort(function (a, b) { return a - b; });

      var daysKey = 'cinema:' + cinemaIdx + ':days';
      (function (idx, map, dayOrder) {
        schedule.renderers[daysKey] = function () {
          return cinemaDayShells(idx, map, dayOrder, schedule);
        };
      })(cinemaIdx, byDate, days);

      var daysSummary = esc(days.length + ' day' + (days.length === 1 ? '' : 's')) +
        '<span class="count">' + list.length + ' session' +
        (list.length === 1 ? '' : 's') + '</span>';
      html += '<div class="cinema-block" data-film-cinema="' + cinemaIdx + '">' +
        '<div class="venue-head">' +
        '<span class="venue-name">' + venueLinkHtml(cinema) + '</span>' +
        (cinema[2] && !suburbInName(cinema)
          ? '<span class="venue-sub">' + esc(cinema[2]) + '</span>' : '') +
        venueActions(cinemaIdx) +
        (nearKm != null ? '<span class="venue-dist">' + esc(fmtKm(nearKm)) + ' ' +
          travelBits(nearKm, cinemaIdx) + '</span>' : '') +
        '</div>' +
        lazyShellHtml('cinema-days', ' data-film-cinema="' + cinemaIdx + '"',
          daysKey, singleCinema, daysSummary, 'lazy-body') +
        '</div>';
    }
    return html;
  }

  function timeDayShells(item, schedule) {
    var html = '';
    var singleDay = item.days.length === 1;
    for (var dd = 0; dd < item.days.length; dd++) {
      var di = item.days[dd];
      var dayRows = item.byDate.get(di);
      var iso = S.bundle.dates[di];
      var rel = relative(iso);
      var key = 'time:' + item.bucket.slug + ':day:' + di;
      schedule.renderers[key] = filmVenueRenderer(dayRows);
      var summary = esc(longDay(iso)) +
        (rel ? ' <span class="badge">' + esc(rel) + '</span>' : '') +
        '<span class="count">' + dayRows.length + ' session' +
        (dayRows.length === 1 ? '' : 's') + '</span>';
      html += lazyShellHtml('day-block', ' data-film-day="' + di + '"',
        key, singleDay, summary, 'day-sub');
    }
    return html;
  }

  /* Time of day first, then the day: "I want this in the evening — which
     nights and which cinemas". */
  function filmByTime(rows, schedule) {
    var buckets = [];
    for (var b = 0; b < TIME_BUCKETS.length; b++) {
      var bucket = TIME_BUCKETS[b];
      var inBucket = [];
      for (var i = 0; i < rows.length; i++) {
        var m = S.rowMinute[rows[i]];
        if (m >= bucket.from && m < bucket.to) inBucket.push(rows[i]);
      }
      if (!inBucket.length) continue;

      var byDate = new Map();
      for (var j = 0; j < inBucket.length; j++) {
        var d = S.rowDate[inBucket[j]];
        var dayGroup = byDate.get(d);
        if (!dayGroup) byDate.set(d, dayGroup = []);
        dayGroup.push(inBucket[j]);
      }
      var days = Array.from(byDate.keys()).sort(function (a, b) { return a - b; });
      buckets.push({ bucket: bucket, rows: inBucket, byDate: byDate, days: days });
    }

    var singleBucket = buckets.length === 1;
    var html = '';
    for (var k = 0; k < buckets.length; k++) {
      var item = buckets[k];
      var key = 'time:' + item.bucket.slug;
      (function (entry) {
        schedule.renderers[key] = function () {
          return timeDayShells(entry, schedule);
        };
      })(item);
      var summary = esc(item.bucket.name) +
        '<span class="count">' + item.rows.length + ' session' +
        (item.rows.length === 1 ? '' : 's') + ' · ' + item.days.length + ' day' +
        (item.days.length === 1 ? '' : 's') + '</span>';
      html += lazyShellHtml('time-block', ' data-film-time="' + esc(item.bucket.slug) + '"',
        key, singleBucket, summary, 'lazy-body');
    }
    return html;
  }

  function fail(message) {
    document.getElementById('main').innerHTML =
      '<div class="error"><h2>Could not load the showtimes</h2><p>' + esc(message) +
      '</p><p>If you opened <code>index.html</code> straight from disk, serve the ' +
      'folder over HTTP instead — browsers block <code>file://</code> requests.</p></div>';
  }

  // ---------------------------------------------------------------- events
  // ---------------------------------------------------------------- search
  var sugIndex = -1;

  var NUMBER_WORDS = { '0': 'zero', '1': 'one', '2': 'two', '3': 'three',
    '4': 'four', '5': 'five', '6': 'six', '7': 'seven', '8': 'eight',
    '9': 'nine', '10': 'ten' };

  /* Map only standalone numerals 0–10 to words ("Dune Part 3" -> "dune part
     three"). Years, larger numbers and attached ordinals are left untouched. */
  function spellNumbers(value) {
    return String(value || '').trim().replace(/\s+/g, ' ')
      .replace(/(^|[^a-z0-9])(10|[0-9])(?=$|[^a-z0-9])/g,
        function (match, lead, num) {
          return lead + (NUMBER_WORDS[num] || num);
        });
  }

  /* How well one string matches: exact, then a prefix, then a word start, then
     anywhere, then punctuation-insensitive. -1 means no match. */
  function matchScore(haystack, q, noNumeralFallback) {
    if (haystack === q) return 100;
    if (haystack.indexOf(q) === 0) return 80;
    if (haystack.indexOf(' ' + q) > 0) return 70;
    if (haystack.indexOf(q) > 0) return 60;
    if (haystack.replace(/[^a-z0-9 ]/g, '').indexOf(q) >= 0) return 40;
    if (noNumeralFallback) return -1;
    var spelledHaystack = spellNumbers(haystack);
    var spelledQuery = spellNumbers(q);
    if (spelledHaystack === haystack && spelledQuery === q) return -1;
    return matchScore(spelledHaystack, spelledQuery, true);
  }

  /* Title search, ranked the way a person types. Published aliases are
     searched too, at a lower weight: "BFF26" finds the film it was listed
     under, but a real title match always outranks an alias. Films come back
     in the bundle's own order for equal scores, so the list is stable between
     keystrokes. */
  function filmHasUpcoming(filmIdx) {
    var rows = S.byFilm.get(filmIdx) || [];
    for (var i = 0; i < rows.length; i++) {
      if (!isPast(rows[i])) return true;
    }
    return false;
  }

  function filmHasPast(filmIdx) {
    var rows = S.byFilm.get(filmIdx) || [];
    for (var i = 0; i < rows.length; i++) {
      if (isPast(rows[i])) return true;
    }
    return false;
  }

  function searchMatches(q, limit, includeHistory) {
    var out = [];
    for (var i = 0; i < S.films.length; i++) {
      var title = S.films[i][1];
      var score = matchScore(title.toLowerCase(), q);
      var aliasHit = '';
      var aliases = S.aliases[S.films[i][0]] || [];
      for (var a = 0; a < aliases.length; a++) {
        var aliasScore = matchScore(String(aliases[a]).toLowerCase(), q, true);
        if (aliasScore >= 0 && aliasScore - 25 > score) {
          score = aliasScore - 25;
          aliasHit = aliases[a];
        }
      }
      if (score >= 0 && (includeHistory || filmHasUpcoming(i))) {
        out.push({ i: i, score: score, title: title, alias: aliasHit });
      }
    }
    out.sort(function (a, b) {
      return b.score - a.score || a.title.localeCompare(b.title);
    });
    return out.slice(0, limit || 6);
  }

  /* Cinema search shares the film matcher's ranking. A venue name is the
     primary signal; chain and suburb matches rank below equally good name
     hits, so "astor" finds The Astor and "fitzroy" finds its suburb's rooms. */
  function searchCinemaMatches(q, limit) {
    var out = [];
    for (var i = 0; i < S.cinemas.length; i++) {
      var c = S.cinemas[i];
      var name = String(c[0] || '');
      var score = matchScore(name.toLowerCase(), q);
      var meta = Math.max(
        matchScore(String(c[1] || '').toLowerCase(), q),
        matchScore(String(c[2] || '').toLowerCase(), q)
      );
      if (meta >= 0) {
        meta -= 25;
        if (meta > score) score = meta;
      }
      if (score >= 0) out.push({ i: i, score: score, title: name });
    }
    out.sort(function (a, b) {
      return b.score - a.score || a.title.localeCompare(b.title);
    });
    return out.slice(0, limit || 6);
  }

  function closeSuggest() {
    var box = document.getElementById('suggest');
    var input = document.getElementById('q');
    sugIndex = -1;
    if (box) { box.hidden = true; box.innerHTML = ''; }
    if (input) {
      input.setAttribute('aria-expanded', 'false');
      input.removeAttribute('aria-activedescendant');
    }
  }

  function renderSuggest(q) {
    var box = document.getElementById('suggest');
    var input = document.getElementById('q');
    if (!box || !input) return;
    var raw = String(q || '').trim();
    var key = raw.toLowerCase();
    if (!key) { closeSuggest(); return; }
    var all = searchMatches(key, 2000);
    var cinemaMatches = searchCinemaMatches(key, 2000);
    var cinemaList = cinemaMatches.slice(0, 2);
    var list = all.slice(0, cinemaList.length ? 4 : 6);
    sugIndex = -1;
    input.removeAttribute('aria-activedescendant');
    if (!all.length && !cinemaList.length) {
      var historical = searchMatches(key, 1, true).length > 0;
      var emptyText = historical
        ? 'No upcoming screenings match \u201c' + esc(raw) +
          '\u201d \u00b7 press Enter for past screenings'
        : 'No films match \u201c' + esc(raw) + '\u201d or any cinema';
      box.innerHTML = '<div class="sug-empty">' + emptyText + '</div>';
      box.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      return;
    }
    var html = '';
    for (var k = 0; k < list.length; k++) {
      var f = S.films[list[k].i];
      var meta = [];
      if (f[2]) meta.push(f[2]);
      if (f[3]) meta.push(f[3]);
      if (f[4]) meta.push(f[4] + ' min');
      if (f[10] > 0) meta.push('IMDb ' + f[10].toFixed(1));
      else if (f[12] > 0) meta.push('MC ' + f[12]);
      if (list[k].alias) meta.push('listed as ' + list[k].alias);
      // role="option" belongs on a non-interactive element in the combobox
      // pattern: focus stays in the input and aria-activedescendant names the
      // row. A <button> here would put a control inside an option.
      html += '<div class="sug" role="option" id="sug-' + k + '"' +
        ' data-key="' + esc(f[0]) + '" aria-selected="false">' +
        (f[6] ? '<span class="sug-thumb"><img src="' + esc(safeHref(f[6])) +
          '" alt="" loading="lazy" referrerpolicy="no-referrer"' +
          ' onerror="this.parentNode.hidden=true"></span>' : '') +
        '<span class="sug-body">' +
          '<span class="sug-title">' + esc(f[1]) + '</span>' +
          (meta.length ? '<span class="sug-meta">' + esc(meta.join(' \u00b7 ')) + '</span>' : '') +
        '</span></div>';
    }
    for (var c = 0; c < cinemaList.length; c++) {
      var cinema = S.cinemas[cinemaList[c].i];
      var id = list.length + c;
      var cmeta = ['Cinema'];
      if (cinema[1]) cmeta.push(cinema[1]);
      if (cinema[2] && !suburbInName(cinema)) cmeta.push(cinema[2]);
      html += '<div class="sug sug-cinema" role="option" id="sug-' + id + '"' +
        ' data-cinema="' + esc(cinema[0]) + '" aria-selected="false">' +
        '<span class="sug-thumb sug-thumb-cinema" aria-hidden="true">' +
        venueIcon('map') + '</span>' +
        '<span class="sug-body">' +
          '<span class="sug-title">' + venueNameHtml(cinema) + '</span>' +
          '<span class="sug-meta">' + esc(cmeta.join(' \u00b7 ')) + '</span>' +
        '</span></div>';
    }
    // Always offer the full list when films matched, even when the quick
    // hits contain what the user wants, and when more cinemas matched than
    // the two quick rows show: the dropdown is a shortcut, the search page
    // is the view.
    if (all.length || cinemaMatches.length > cinemaList.length) {
      var total = all.length + cinemaMatches.length;
      var cinemaOnly = !all.length;
      html += '<div class="sug sug-all" role="option" id="sug-' +
        (list.length + cinemaList.length) +
        '" aria-selected="false" data-search-all="' + esc(raw) + '">' +
        '<span class="sug-all-icon" aria-hidden="true">' +
          '<svg viewBox="0 0 20 20" focusable="false">' +
          '<rect x="3" y="3" width="5.5" height="5.5" rx="1" fill="none"' +
          ' stroke="currentColor" stroke-width="1.6"/>' +
          '<rect x="11.5" y="3" width="5.5" height="5.5" rx="1" fill="none"' +
          ' stroke="currentColor" stroke-width="1.6"/>' +
          '<rect x="3" y="11.5" width="5.5" height="5.5" rx="1" fill="none"' +
          ' stroke="currentColor" stroke-width="1.6"/>' +
          '<rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1" fill="none"' +
          ' stroke="currentColor" stroke-width="1.6"/></svg></span>' +
        '<span class="sug-body">' +
          '<span class="sug-title">' + (cinemaOnly
            ? 'See all ' + cinemaMatches.length + ' cinema' +
              (cinemaMatches.length === 1 ? '' : 's')
            : 'See all ' + total + ' result' + (total === 1 ? '' : 's')) +
          '</span>' +
          '<span class="sug-meta">' + (cinemaOnly
            ? 'Open the cinema list for \u201c' + esc(raw) + '\u201d'
            : 'Open the poster grid for \u201c' + esc(raw) + '\u201d') +
          '</span>' +
        '</span></div>';
    }
    box.innerHTML = html;
    box.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function moveSuggest(delta) {
    var box = document.getElementById('suggest');
    var items = box ? box.querySelectorAll('.sug') : null;
    if (!items || !items.length) return false;
    sugIndex = (sugIndex + delta + items.length) % items.length;
    for (var i = 0; i < items.length; i++) {
      items[i].setAttribute('aria-selected', i === sugIndex ? 'true' : 'false');
    }
    var input = document.getElementById('q');
    if (input) input.setAttribute('aria-activedescendant', 'sug-' + sugIndex);
    if (items[sugIndex].scrollIntoView) {
      items[sugIndex].scrollIntoView({ block: 'nearest' });
    }
    return true;
  }

  function openFilm(key) {
    var input = document.getElementById('q');
    if (input) input.value = '';
    closeSuggest();
    location.hash = '#/film/' + encodeURIComponent(key);
  }

  function openCinema(name) {
    var input = document.getElementById('q');
    if (input) input.value = '';
    closeSuggest();
    location.hash = '#/cinema/' + encodeURIComponent(name);
  }

  function goSearch(q, includeHistory) {
    var text = String(q || '').trim();
    if (!text) return;
    var input = document.getElementById('q');
    if (input) input.value = text;
    closeSuggest();
    var hash = '#/search/' + encodeURIComponent(text) + (includeHistory ? '?history=1' : '');
    if (location.hash === hash) render();
    else location.hash = hash;
  }

  function onSearchHistory(event) {
    var btn = event.target.closest('[data-search-history]');
    if (!btn) return;
    var on = btn.getAttribute('aria-pressed') !== 'true';
    var q = S.route && S.route.q ? S.route.q : '';
    goSearch(q, on);
  }

  function submitSearch() {
    var input = document.getElementById('q');
    var q = input ? input.value.trim() : '';
    if (!q) {
      if (S.route && S.route.name === 'search') {
        closeSuggest();
        location.hash = '#/';
      }
      return;
    }
    var box = document.getElementById('suggest');
    var items = box && sugIndex >= 0 ? box.querySelectorAll('.sug') : null;
    if (items && items[sugIndex]) {
      // A highlighted suggestion is a direct shortcut; the "see all" row and
      // plain Enter both open the full grid.
      var cinema = items[sugIndex].getAttribute('data-cinema');
      if (cinema) { openCinema(cinema); return; }
      var key = items[sugIndex].getAttribute('data-key');
      if (key) { openFilm(key); return; }
    }
    goSearch(q);
  }

  /* Chips toggle on click; selects only react to change. Handling a select on
     click would re-render the bar while its native menu is still open. */
  function focusIfPresent(selector) {
    var next = document.querySelector(selector);
    if (!next) return;
    try { next.focus({ preventScroll: true }); } catch (e) { next.focus(); }
  }

  function onChip(event) {
    if (event.target.closest('#filter-toggle')) {
      S.filtersOpen = !S.filtersOpen;
      syncControls();
      return;
    }
    var chip = event.target.closest('[data-filter]');
    if (!chip) return;
    var key = chip.getAttribute('data-filter');
    if (key === 'imax-go') {
      S.filters.imax = true;
      location.hash = '#/day/' + (S.bundle.dates[S.today] || '');
      return;
    }
    S.filters[key] = !S.filters[key];
    render();
    resetFilterScroll();
    focusIfPresent('[data-filter="' + key + '"]');
  }

  function onSelect(event) {
    var id = event.target.id;
    if (id === 'cinema-type') {
      S.filters.kind = event.target.value;
      if (S.filters.chain && chainsFor(S.filters.kind).indexOf(S.filters.chain) < 0) {
        S.filters.chain = '';
      }
    } else if (id === 'chain') S.filters.chain = event.target.value;
    else if (id === 'genre') S.filters.genre = event.target.value;
    else if (id === 'after') S.filters.after = parseInt(event.target.value, 10) || 0;
    else if (id === 'within') S.filters.within = parseInt(event.target.value, 10) || 0;
    else return;
    render();
    resetFilterScroll();
    focusIfPresent('#' + id);
  }

  function onView(event) {
    var btn = event.target.closest('[data-view]');
    if (!btn) return;
    var kind = btn.getAttribute('data-view-kind');
    var value = btn.getAttribute('data-view');
    if (kind === 'film') S.filmGroup = value;
    else S.group = value;
    saveView();
    render();
    focusIfPresent('[data-view="' + value + '"][data-view-kind="' + kind + '"]');
  }

  function onSort(event) {
    var id = event.target.id;
    if (id === 'sort') {
      S.sort = event.target.value;
      S.sortSaved = true;
      try { localStorage.setItem('cinemelb-sort', S.sort); } catch (e) { /* private mode */ }
    } else if (id === 'search-sort') {
      S.searchSort = event.target.value;
      saveView();
    } else if (id === 'film-sort') {
      var value = event.target.value;
      if (value !== 'soonest' && value !== 'car' && value !== 'pt' && value !== 'near') return;
      if (sortNeedsPlace(value) && !S.place) return;
      S.filmSort = value;
      saveView();
    } else {
      return;
    }
    render();
    focusIfPresent('#' + id);
  }

  function onSoonToggle(event) {
    var summary = event.target.closest ? event.target.closest('summary.soon-head') : null;
    if (!summary) return;
    var details = summary.parentNode;
    if (!details || !details.classList || !details.classList.contains('soon')) return;
    // Click fires before the default toggle, so details.open is still the old state.
    S.soonOpen = details.open ? 'closed' : 'open';
    try { localStorage.setItem('cinemelb-soon', S.soonOpen); } catch (e) { /* private mode */ }
  }

  function onLayout(event) {
    var btn = event.target.closest('[data-layout-toggle]');
    if (!btn) return;
    S.layout = S.layout === 'grid' ? 'list' : 'grid';
    // The grid is a film-card layout, so switching to it also selects that
    // grouping rather than showing a grid button over a cinema list.
    if (S.layout === 'grid') S.group = 'film';
    saveView();
    render();
    focusIfPresent('[data-layout-toggle]');
  }

  function saveView() {
    try {
      localStorage.setItem('cinemelb-view',
        JSON.stringify({
          group: S.group,
          filmGroup: S.filmGroup,
          filmSort: S.filmSort,
          layout: S.layout,
          searchSort: S.searchSort
        }));
    } catch (e) { /* private mode */ }
  }

  function syncThemeButton() {
    var theme = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
    var btn = document.getElementById('theme');
    if (btn) {
      var label = theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme';
      btn.setAttribute('aria-label', label);
      btn.setAttribute('title', label);
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#0b0b14' : '#f6f4ef');
  }

  function onTheme() {
    var root = document.documentElement;
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    syncThemeButton();
    try { localStorage.setItem('cinemelb-theme', next); } catch (e) { /* private mode */ }
  }

  function refreshSoon() {
    var old = document.querySelector('#main .soon');
    if (!old || !S.soonContext) return;
    var html = startingSoon(S.soonContext.rows, S.soonContext.isToday);
    if (!html) { old.remove(); return; }
    var wasOpen = old.open;
    var hadFocus = old.contains(document.activeElement);
    var tmp = document.createElement('div');
    tmp.innerHTML = html;
    var next = tmp.firstElementChild;
    if (!next) return;
    next.open = wasOpen;
    old.parentNode.replaceChild(next, old);
    if (hadFocus) {
      var summary = next.querySelector('summary');
      if (summary) { try { summary.focus({ preventScroll: true }); } catch (e) {} }
    }
  }

  function tickClock() {
    var now = melbourneNow();
    var prevMinute = S.nowMinute;
    S.nowMinute = now.minute;
    var el = document.getElementById('clock');
    if (el) el.textContent = clock(now.minute) + ' Melbourne';
    // boot() starts the clock before the bundle arrives, so there is no
    // calendar to roll yet.
    if (!S.bundle) return;
    var idx = S.bundle.dates.indexOf(now.date);
    if (idx >= 0 && idx !== S.today) { S.today = idx; render(); return; }
    if (S.nowMinute !== prevMinute) refreshSoon();
  }

  function boot() {
    try {
      var saved = localStorage.getItem('cinemelb-theme');
      if (saved) document.documentElement.setAttribute('data-theme', saved);
      syncThemeButton();
      var savedPlace = localStorage.getItem('cinemelb-place');
      if (savedPlace) {
        var p = JSON.parse(savedPlace);
        if (p && typeof p.lat === 'number' && typeof p.lon === 'number') {
          S.place = p;
          var savedInput = document.getElementById('near-q');
          if (savedInput) savedInput.value = p.name || '';
        }
      }
      loadAlerts();
      var savedView = JSON.parse(localStorage.getItem('cinemelb-view') || 'null');
      if (savedView) {
        if (savedView.group) S.group = savedView.group;
        if (savedView.filmGroup) S.filmGroup = savedView.filmGroup;
        if (savedView.filmSort === 'soonest' || savedView.filmSort === 'car' ||
            savedView.filmSort === 'pt' || savedView.filmSort === 'near') {
          S.filmSort = savedView.filmSort;
        } else if (savedView.cinemaSort === 'distance') {
          S.filmSort = 'near';
        } else if (savedView.cinemaSort === 'time') {
          S.filmSort = 'soonest';
        }
        if (savedView.layout === 'grid' || savedView.layout === 'list') {
          S.layout = savedView.layout;
        }
        if (savedView.searchSort) S.searchSort = savedView.searchSort;
      }
      var savedSoon = localStorage.getItem('cinemelb-soon');
      if (savedSoon === 'open' || savedSoon === 'closed') S.soonOpen = savedSoon;
      var savedSort = localStorage.getItem('cinemelb-sort');
      // A stored sort can name a mode this build dropped, or a travel mode
      // whose place is gone; only a known key is restored.
      for (var si = 0; si < SORTS.length; si++) {
        if (SORTS[si][0] === savedSort) { S.sort = savedSort; S.sortSaved = true; }
      }
    } catch (e) { /* private mode */ }
    if (!S.sortSaved && S.place) S.sort = 'near';
    if (!S.place && sortNeedsPlace(S.filmSort)) S.filmSort = 'soonest';

    var input = document.getElementById('q');

    document.getElementById('near-me').addEventListener('click', requestLocation);
    document.getElementById('near-toggle').addEventListener('click', function () {
      S.nearOpen = !S.nearOpen;
      syncControls();
      focusIfPresent(S.nearOpen ? '#near-q' : '#near-toggle');
    });
    document.getElementById('near-form').addEventListener('submit', submitNear);
    document.getElementById('nearbar').addEventListener('click', function (event) {
      if (event.target.closest('[data-near-clear]')) clearPlace();
    });

    document.getElementById('search').addEventListener('submit', function (e) {
      e.preventDefault();
      submitSearch();
    });

    input.addEventListener('input', function () {
      if (!S.bundle) return;
      renderSuggest(input.value.trim());
    });

    input.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown') {
        if (moveSuggest(1)) event.preventDefault();
      } else if (event.key === 'ArrowUp') {
        if (moveSuggest(-1)) event.preventDefault();
      } else if (event.key === 'Enter') {
        // Handle Enter here rather than leaning on implicit form submission:
        // it is one code path whether a suggestion is highlighted or not.
        if (sugIndex >= 0 || input.value.trim()) {
          event.preventDefault();
          submitSearch();
        }
      } else if (event.key === 'Escape') {
        // Close the popup, keep the query and the caret where they were.
        // type="search" would otherwise let the UA clear the field.
        event.preventDefault();
        closeSuggest();
      }
    });

    document.getElementById('suggest').addEventListener('click', function (event) {
      var all = event.target.closest('[data-search-all]');
      if (all) { goSearch(all.getAttribute('data-search-all')); return; }
      var sug = event.target.closest('.sug');
      if (!sug) return;
      var cinema = sug.getAttribute('data-cinema');
      if (cinema) { openCinema(cinema); return; }
      openFilm(sug.getAttribute('data-key'));
    });

    // "/" focuses search from anywhere that is not already a text field.
    document.addEventListener('keydown', function (event) {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      var tag = (event.target.tagName || '').toLowerCase();
      if (event.key === '/' && tag !== 'input' && tag !== 'textarea') {
        event.preventDefault();
        input.focus();
        input.select();
      }
    });

    document.addEventListener('click', function (event) {
      var skip = event.target.closest ? event.target.closest('a.skip') : null;
      if (skip) {
        event.preventDefault();
        var mainEl = document.getElementById('main');
        if (!mainEl) return;
        var landing = mainEl.querySelector('h1') || mainEl;
        var topBar = document.querySelector('.top');
        var railEl = document.getElementById('rail');
        var covered = topBar ? topBar.getBoundingClientRect().bottom : 0;
        if (railEl && !railEl.hidden) {
          covered = Math.max(covered, railEl.getBoundingClientRect().bottom);
        }
        var y = landing.getBoundingClientRect().top + window.scrollY - covered - 8;
        try { mainEl.focus({ preventScroll: true }); } catch (e) { mainEl.focus(); }
        window.scrollTo(0, Math.max(0, y));
        return;
      }
      if (event.target.closest('[data-clear]')) {
        S.filters = { accessible: false, imax: false, kind: '', chain: '', genre: '', later: false, after: 0, within: 0 };
        render();
        resetFilterScroll();
        focusIfPresent('#filters [data-filter]');
      }
    });

    document.getElementById('filters').addEventListener('click', onChip);
    document.getElementById('filters').addEventListener('change', onSelect);
    document.getElementById('main').addEventListener('click', onAlertsClick);
    document.getElementById('main').addEventListener('submit', onAlertSubmit);
    document.getElementById('main').addEventListener('click', onChip);
    document.getElementById('main').addEventListener('click', onView);
    document.getElementById('main').addEventListener('click', onSearchHistory);
    document.getElementById('main').addEventListener('click', onLayout);
    document.getElementById('main').addEventListener('click', onSoonToggle);
    document.getElementById('main').addEventListener('click', onSeatMap);
    document.getElementById('main').addEventListener('change', onSort);
    // `toggle` does not bubble, so delegate in the capture phase.
    document.addEventListener('toggle', onFilmToggle, true);
    document.addEventListener('toggle', onCardToggle, true);
    document.getElementById('theme').addEventListener('click', onTheme);
    window.addEventListener('hashchange', function () {
      closeSuggest();
      render();
    });

    try {
      var st = history.state && typeof history.state === 'object' ? history.state : {};
      if (typeof st.scrollY !== 'number') {
        st.scrollY = 0;
        history.replaceState(st, '');
      }
    } catch (e) { /* history state unavailable */ }
    var scrollPending = false;
    window.addEventListener('scroll', function () {
      if (scrollPending) return;
      scrollPending = true;
      var save = function () {
        scrollPending = false;
        try {
          var prev = history.state && typeof history.state === 'object' ? history.state : {};
          prev.scrollY = window.scrollY;
          history.replaceState(prev, '');
        } catch (e) { /* history state unavailable */ }
      };
      if (window.requestAnimationFrame) window.requestAnimationFrame(save);
      else save();
    }, { passive: true });

    tickClock();
    setInterval(tickClock, 30000);
    loadBundle();
  }

  // ------------------------------------------------------- design harness
  // Frozen access for cinemelb/web/gallery.html: the gallery calls the same
  // render functions the app calls, so it cannot drift from the shipped markup.
  if (typeof window !== 'undefined') {
    window.CINEMELB = Object.freeze({
      version: 2,
      hydrate: hydrate,
      state: S,
      render: Object.freeze({
        filmCard: filmCard,
        filmBadges: filmBadges,
        startingSoon: startingSoon,
        filmTile: filmTile,
        posterTile: posterTile,
        scoreChips: scoreChips,
        scoreBits: scoreBits,
        sessions: sessions,
        venueBlocks: venueBlocks,
        cinemaCard: cinemaCard,
        dayByTime: dayByTime,
        viewBar: viewBar,
        rail: renderRail,
        filters: renderFilters,
        suggest: renderSuggest,
        film: renderFilm,
        search: renderSearch,
        day: renderDay,
        cinemas: renderCinemas,
        cinema: renderCinema,
        imax: renderImax,
        pageNav: pageNav,
        trendCard: trendCard,
        statCard: statCard,
        statRow: statRow,
        trending: renderTrending,
        stats: renderStats,
        offbeat: renderOffbeat,
        retro: renderRetro,
        alerts: renderAlerts,
        freshness: freshnessBar,
        usage: usageSection,
        chainBadge: chainBadge,
        // A travel pair in isolation, so the gallery can render the real chip
        // rather than a copy of the markup.
        travelLine: travelBits
      })
    });
  }

  // The gallery sets this flag before loading app.js and drives hydrate()
  // itself, with a bundle it fetches from the built dist directory.
  if (typeof window !== 'undefined' && window.__CINEMELB_GALLERY__) {
    return;
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
