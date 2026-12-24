#!/usr/bin/env python3
"""Fetch the cheapest nonstop fares from every departure airport.

Uses the Travelpayouts (Aviasales) Data API, which needs your API token:

    TRAVELPAYOUTS_TOKEN=... python3 tools/update_fares.py

The token is read from the environment, or from a .env file in the project
folder (git-ignored). It is never written anywhere. In GitHub Actions it
comes from the repository secret TRAVELPAYOUTS_TOKEN.

Writes assets/data/world/fares.json:

    {"source": ..., "checked": "2026-11-30", "currency": "SGD",
     "fares": {"BLR": {"bkk": [123, "IndiGo", "11 Dec 2026"], ...}, ...}}

Each fare is the cheapest one-way nonstop price in Singapore dollars that
Aviasales users found recently, the airline, and the date of that flight,
then the number of stops (0) and the day this job last saw that price.
Places are keyed by the place ids in routes.json.

It also writes the cheapest real round trip for each route under
"returns", with both flight dates:

     "returns": {"SIN": {"hkt": [214, "Scoot", "2027-01-23", "2027-01-26", 0, "2026-12-09"], ...}}

(price, airline, day out, day back, stops, day last seen).

And under "dated", every round trip seen for exact dates in the next three
months (up to 14 nights), so a weekend or days picked in the app show their
own price, never one for other days:

     "dated": {"SIN": {"kul": [[246, "2026-12-24", 3, "TR", 0], ...]}}

(price, day out, nights, airline code, stops; cheapest first, 15 per place).
Flights leaving today are left out of all three, since they are gone before
most people see them. The app shows
that price and opens the booking sites on exactly those dates, so what
people see there matches. Two times the one-way fare is only the fallback
for routes without one: a one-way price is often for a quiet day, and the
way back on the same trip can cost far more.

So that prices don't go missing in the app:
- Airports the fares site knows by another code are asked for by that code
  (Bishkek is BSZ there, Alexandria is ALY), see API_CODE.
- An airport with no nonstop prices at all gets the cheapest prices with
  stops to the same places instead (the 4th number says how many stops).
- A route that had a price recently but not today keeps it for up to
  KEEP_DAYS days, as long as that flight hasn't left yet. The last copy is
  read from FARES_BASELINE (the website's fares.json in GitHub Actions),
  else from the copy in this repository.
- If far fewer fresh prices come back than last time, fare_alert.txt says
  so and the GitHub job fails, so GitHub emails you. The kept prices still
  go out, so the app keeps showing prices meanwhile.
Routes with no price at all are left out, and the app shows "No price yet"
for them.

It also refreshes assets/data/world/currencies.json, the exchange rates the
app uses to show prices in the currency of the country you fly from (from
open.er-api.com, free, no key). If that fails the app keeps built-in rates.
"""
import concurrent.futures
import datetime
import http.client
import json
import os
import pathlib
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from airline_names import name_for, travelpayouts_names

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORLD = ROOT / 'assets' / 'data' / 'world'
# Where routes.json is read from and fares.json written to. The website runs
# this script too (its .github/workflows/fares.yml, 8 times a day, free there
# because that repository is public), with its own copies of both files:
#   FARES_ROUTES=data/app/v1/routes.json FARES_OUT=data/fares.json FARES_NO_RATES=1
ROUTES_FILE = pathlib.Path(os.environ.get('FARES_ROUTES') or WORLD / 'routes.json')
FARES_FILE = pathlib.Path(os.environ.get('FARES_OUT') or WORLD / 'fares.json')
API = 'https://api.travelpayouts.com/aviasales/v3/prices_for_dates'


def token():
    t = os.environ.get('TRAVELPAYOUTS_TOKEN', '').strip()
    env = ROOT / '.env'
    if not t and env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition('=')
            if key.strip() == 'TRAVELPAYOUTS_TOKEN':
                t = value.strip().strip('"').strip("'")
    if not t:
        sys.exit('No TRAVELPAYOUTS_TOKEN. Put it in .env or the environment (see the README).')
    return t


# Airports the fares site knows by a different code: our code -> theirs.
# Bishkek's Manas airport is BSZ on Aviasales (FRU gives "unknown location
# code"); Alexandria's Borg El Arab (HBE) is "not flightable" there, but the
# city code ALY works.
API_CODE = {'FRU': 'BSZ', 'HBE': 'ALY'}
# And back, for destinations in their answers.
FROM_API = {v: k for k, v in API_CODE.items()}

# How long a route keeps its last price when a day's check doesn't find one.
KEEP_DAYS = 14

# Fewer fresh prices than this share of last time's means something is
# wrong with the fares site or the token.
ALERT_SHARE = 0.7


# How many airports are asked about at once, and how many questions a minute
# they share. The fares site allows 600 a minute; this is under half, since
# the website's job and the app repository's can run at the same time.
WORKERS = 6
PER_MINUTE = 280

# After this long, airports not asked about yet keep their last prices, so a
# slow day still publishes the rest before GitHub's time limit for the job.
MAX_MINUTES = 60

_turn_lock = threading.Lock()
_next_turn = 0.0


def wait_turn():
    """Spaces the questions of all the workers out evenly."""
    global _next_turn
    with _turn_lock:
        now = time.monotonic()
        turn = max(now, _next_turn)
        _next_turn = turn + 60 / PER_MINUTE
    time.sleep(turn - now)


def fetch(origin, tok, page, direct=True, one_way=True, **dates):
    """One page of prices from [origin]. With [dates] (departure_at, and
    return_at), every price seen for those dates, not only the cheapest per
    place."""
    query = urllib.parse.urlencode({
        'origin': API_CODE.get(origin, origin),
        'currency': 'sgd',
        'one_way': 'true' if one_way else 'false',
        **({} if dates else {'direct': 'true' if direct else 'false'}),
        'unique': 'false' if dates else 'true',
        'sorting': 'price',
        'limit': 1000,
        'page': page,
        **dates,
    })
    req = urllib.request.Request(f'{API}?{query}', headers={'X-Access-Token': tok, 'Accept-Encoding': 'identity'})
    for attempt in range(4):
        wait_turn()
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit(f'Travelpayouts refused the token (HTTP {e.code}). Check TRAVELPAYOUTS_TOKEN.')
            if e.code != 429 and e.code < 500:
                # One airport the API won't take (seen: HTTP 400 for FRU)
                # shouldn't stop every other airport getting fares.
                body = e.read().decode('utf-8', 'replace')[:200]
                print(f'  {origin}: skipped, HTTP {e.code} {body}', file=sys.stderr)
                return {'data': []}
        except (OSError, http.client.HTTPException, ValueError):
            pass  # no answer, or one cut short: ask again
        time.sleep(2 ** attempt * 3)
    print(f'  {origin}: gave up after retries', file=sys.stderr)
    return {'data': []}


def nice_date(iso):
    try:
        d = datetime.date.fromisoformat(iso[:10])
    except ValueError:
        return ''
    return f'{d.day} {d.strftime("%b %Y")}'


def flight_day(nice):
    """The day of a fare's flight, from nice_date's "2 Dec 2026", or None."""
    try:
        return datetime.datetime.strptime(nice, '%d %b %Y').date()
    except ValueError:
        return None


def previous_fares():
    """The fares published last time, by airport then place, or {}, the day
    they were checked, and the round trips published with them."""
    paths = [p for p in os.environ.get('FARES_BASELINE', '').split(':') if p]
    paths.append(str(FARES_FILE))
    for path in paths:
        try:
            data = json.loads(pathlib.Path(path).read_text())
            fares = data.get('fares')
            if isinstance(fares, dict) and fares:
                checked = data.get('checked', '')
                print(f'Last fares: {path} ({checked})')
                returns = data.get('returns')
                dated = data.get('dated')
                return (fares, checked, returns if isinstance(returns, dict) else {},
                        dated if isinstance(dated, dict) else {})
        except (OSError, ValueError):
            continue
    return {}, '', {}, {}


def keep_old(out, old, old_checked, routes, today):
    """Adds last time's price for routes that got none today, if it was seen
    in the last KEEP_DAYS days and its flight hasn't left. Returns how many."""
    kept = 0
    for code, origin in routes['origins'].items():
        places = {r[0] for r in origin['routes']}
        for place, f in (old.get(code) or {}).items():
            if place not in places or place in out.get(code, {}) or not isinstance(f, list) or len(f) < 3:
                continue
            seen = f[4] if len(f) > 4 else old_checked
            try:
                age = (today - datetime.date.fromisoformat(seen)).days
            except (TypeError, ValueError):
                continue
            leaves = flight_day(f[2])
            if age > KEEP_DAYS or leaves is None or leaves <= today:
                continue
            out.setdefault(code, {})[place] = [f[0], f[1], f[2], f[3] if len(f) > 3 else 0, seen]
            kept += 1
    for code in out:
        out[code] = dict(sorted(out[code].items()))
    return kept


RATES_API = 'https://open.er-api.com/v6/latest/SGD'
CURRENCIES = ['AED', 'AUD', 'BHD', 'BND', 'CAD', 'CNY', 'EUR', 'GBP', 'HKD', 'IDR', 'INR', 'JPY', 'KRW',
              'KWD', 'LAK', 'MMK', 'MNT', 'MOP', 'MYR', 'NZD', 'OMR', 'PHP', 'QAR', 'RUB', 'SAR', 'THB',
              'TWD', 'USD', 'VND', 'UZS', 'KZT', 'KGS', 'TJS', 'TRY',
              'CHF', 'SEK', 'NOK', 'DKK', 'ISK', 'BRL', 'MXN', 'ARS',
              'MAD', 'EGP', 'JOD', 'NGN', 'KES', 'PKR', 'BDT', 'NPR', 'ZAR', 'LKR', 'ILS', 'PLN', 'GEL',
              'CLP', 'CZK', 'HUF', 'RON', 'PEN']


def update_rates():
    try:
        with urllib.request.urlopen(RATES_API, timeout=60) as r:
            data = json.loads(r.read().decode('utf-8'))
        rates = {c: data['rates'][c] for c in CURRENCIES if c in data.get('rates', {})}
    except Exception as e:  # noqa: BLE001 - rates are a nice-to-have
        print(f'Exchange rates not updated: {e}', file=sys.stderr)
        return
    (WORLD / 'currencies.json').write_text(json.dumps({
        'source': 'open.er-api.com',
        'checked': datetime.date.today().isoformat(),
        'base': 'SGD',
        'rates': rates,
    }, indent=1, sort_keys=True) + '\n')
    print(f'{len(rates)} exchange rates updated')


def iso_day(text):
    """"2027-01-23T08:40:00+08:00" -> "2027-01-23", or '' if not a date."""
    try:
        return datetime.date.fromisoformat((text or '')[:10]).isoformat()
    except ValueError:
        return ''


def keep_old_returns(out, old, routes, today):
    """Like keep_old, for round trips: last time's round trip for routes that
    got none today, if seen in the last KEEP_DAYS days and not left yet."""
    kept = 0
    for code, origin in routes['origins'].items():
        places = {r[0] for r in origin['routes']}
        for place, f in (old.get(code) or {}).items():
            if place not in places or place in out.get(code, {}) or not isinstance(f, list) or len(f) < 6:
                continue
            try:
                age = (today - datetime.date.fromisoformat(f[5])).days
                leaves = datetime.date.fromisoformat(f[2])
            except (TypeError, ValueError):
                continue
            if age > KEEP_DAYS or leaves <= today:
                continue
            out.setdefault(code, {})[place] = f[:6]
            kept += 1
    for code in out:
        out[code] = dict(sorted(out[code].items()))
    return kept


# Exact-date round trips: up to this many nights, and this many per place.
DATED_NIGHTS = 14
DATED_PER_PLACE = 15


def date_queries(today):
    """What to ask for exact-date round trips: this month and the next two
    (every date pair seen in them), then the next 4 Friday-to-Sunday
    weekends one by one, since those are what people pick most."""
    qs = []
    for m in range(3):
        y, mo = today.year + (today.month - 1 + m) // 12, (today.month - 1 + m) % 12 + 1
        qs.append({'departure_at': f'{y}-{mo:02d}'})
    friday = today + datetime.timedelta(days=(4 - today.weekday()) % 7)
    for w in range(4):
        fri = friday + datetime.timedelta(weeks=w)
        qs.append({'departure_at': fri.isoformat(), 'return_at': (fri + datetime.timedelta(days=2)).isoformat()})
    return qs


def dated_trips(code, tok, place_of, km, carriers, tp_names, today):
    """Round trips from airport [code] for exact dates, by place:
    [price, day out, nights, airline, stops], cheapest first."""
    seen = {}
    for q in date_queries(today):
        for page in (1, 2):
            data = fetch(code, tok, page, one_way=False, **q).get('data') or []
            for f in data:
                place = place_of(f)
                price = f.get('price')
                out_day, back_day = iso_day(f.get('departure_at')), iso_day(f.get('return_at'))
                if not place or not out_day or not back_day or not isinstance(price, (int, float)):
                    continue
                out = datetime.date.fromisoformat(out_day)
                nights = (datetime.date.fromisoformat(back_day) - out).days
                if out <= today or not 0 <= nights <= DATED_NIGHTS or not plausible(price / 2, km.get(place, 0)):
                    continue
                key = (place, out_day, nights)
                if key not in seen or price < seen[key][0]:
                    stops = f.get('transfers') if isinstance(f.get('transfers'), int) else 0
                    # The airline's 2-letter code, not its name, to keep the
                    # file small; the app names it from routes.json.
                    seen[key] = [round(price), out_day, nights, f.get('airline') or '', stops]
            if len(data) < 1000:
                break
    by_place = {}
    for (place, _, _), trip in seen.items():
        by_place.setdefault(place, []).append(trip)
    return {p: sorted(t)[:DATED_PER_PLACE] for p, t in sorted(by_place.items())}


def best_returns(trips, exact, today, airline_name):
    """The round trip to show for each place when no dates are picked: the
    cheapest of the fares site's own cheapest ([trips]) and the exact-date
    ones ([exact]), since the site's "cheapest" is sometimes dearer than one
    it lists for exact dates.

    Nonstop still wins over stops. A trip there and back on the same day only
    counts when there is no other, and one leaving today never does."""
    def rank(t):
        return (t[2] == t[3], t[4] > 0, t[0])

    best = {p: t for p, t in trips.items() if t[2] > today.isoformat()}
    for place, dated in exact.items():
        for price, out_day, nights, airline, stops in dated:
            back = datetime.date.fromisoformat(out_day) + datetime.timedelta(days=nights)
            trip = [price, airline_name(airline), out_day, back.isoformat(), stops, today.isoformat()]
            if out_day > today.isoformat() and (place not in best or rank(trip) < rank(best[place])):
                best[place] = trip
    return best


def plausible(price, km):
    """Leaves out fares that can't be real (S$2 Barcelona to Olbia, S$6,355
    Dubai to Zurich, S$1,643 for Lufthansa's Frankfurt-Strasbourg bus): under
    S$8, or over S$800 plus S$1 a km."""
    return 8 <= price <= 800 + max(km, 0)


def fetch_airport(code, origin, tok, carriers, tp_names, today):
    """All the fares from one airport: the cheapest one way by place, the
    round trip to show by place, the exact-date round trips by place, and how
    many one-way prices came back."""
    # Airport code -> place id, for the places this airport flies to nonstop.
    by_airport = {r[4]: r[0] for r in origin['routes']}
    by_place = {r[0].upper(): r[0] for r in origin['routes']}
    km = {r[0]: r[2] for r in origin['routes']}

    def place_of(f):
        airport = f.get('destination_airport')
        city = f.get('destination')
        # Their code first (ALY is also its own airport), then ours.
        return (by_airport.get(airport) or by_place.get(city)
                or by_airport.get(FROM_API.get(airport)) or by_place.get(FROM_API.get(city)))

    best = {}
    raw = 0
    # Nonstop prices first. With none at all, prices with stops to the
    # same places, so the airport isn't left without any.
    for direct in (True, False):
        for page in (1, 2):
            data = fetch(code, tok, page, direct).get('data') or []
            raw += len(data)
            for f in data:
                place = place_of(f)
                price = f.get('price')
                if not place or not isinstance(price, (int, float)) or not plausible(price, km.get(place, 0)):
                    continue
                leaves = iso_day(f.get('departure_at'))
                if leaves and leaves <= today.isoformat():
                    continue  # leaving today: gone before most people see it
                if place not in best or price < best[place][0]:
                    airline = f.get('airline') or ''
                    stops = f.get('transfers') if isinstance(f.get('transfers'), int) else (0 if direct else 1)
                    best[place] = [round(price), name_for(airline, carriers, tp_names),
                                   nice_date(f.get('departure_at', '')), stops, today.isoformat()]
            if len(data) < 1000:
                break
        if best:
            break
    # The cheapest real round trip to each place, nonstop where there is
    # one, with both dates, so the booking link can open those dates.
    # Then round trips with stops for the places that had no nonstop one,
    # so as many places as possible get a real return price (Thomas:
    # always show return prices, 2026-12-10).
    trips = {}
    for direct in (True, False):
        for page in (1, 2):
            data = fetch(code, tok, page, direct, one_way=False).get('data') or []
            for f in data:
                place = place_of(f)
                price = f.get('price')
                out_day, back_day = iso_day(f.get('departure_at')), iso_day(f.get('return_at'))
                if (not place or not out_day or not back_day or back_day < out_day
                        or not isinstance(price, (int, float))
                        or not plausible(price / 2, km.get(place, 0))):
                    continue
                if not direct and place in trips and trips[place][4] == 0:
                    continue  # a nonstop round trip wins, even if dearer
                if place not in trips or price < trips[place][0]:
                    airline = f.get('airline') or ''
                    stops = f.get('transfers') if isinstance(f.get('transfers'), int) else (0 if direct else 1)
                    trips[place] = [round(price), name_for(airline, carriers, tp_names),
                                    out_day, back_day, stops, today.isoformat()]
            if len(data) < 1000:
                break
    # Prices for exact dates, so a picked weekend shows its own price.
    exact = dated_trips(code, tok, place_of, km, carriers, tp_names, today)
    trips = best_returns(trips, exact, today, lambda c: name_for(c, carriers, tp_names))
    return best, trips, exact, raw


def main():
    if not os.environ.get('FARES_NO_RATES'):
        update_rates()
    tok = token()
    routes = json.loads(ROUTES_FILE.read_text())
    carriers = routes['carriers']
    # Fares can use codes the route data doesn't list; Travelpayouts' own
    # airline list names most of them. Unknown codes get no name ('').
    tp_names = travelpayouts_names()
    today = datetime.date.today()
    old, old_checked, old_returns, old_dated = previous_fares()
    out = {}
    returns = {}
    dated = {}
    stop = time.monotonic() + MAX_MINUTES * 60

    def ask(item):
        if time.monotonic() > stop:
            return None
        return fetch_airport(*item, tok, carriers, tp_names, today)

    late = 0
    pool = concurrent.futures.ThreadPoolExecutor(WORKERS)
    try:
        # map gives the answers in the order of the airports.
        for (code, origin), answer in zip(routes['origins'].items(), pool.map(ask, routes['origins'].items())):
            best, trips, exact, raw = answer or ({}, {}, {}, 0)
            if best:
                out[code] = dict(sorted(best.items()))
            if trips:
                returns[code] = dict(sorted(trips.items()))
            if exact:
                dated[code] = exact
            elif old_dated.get(code):
                # None today (the fares site having a bad moment): keep the last
                # ones whose flights haven't left.
                kept_dated = {p: [t for t in v if isinstance(t, list) and len(t) > 1 and str(t[1]) > today.isoformat()]
                              for p, v in old_dated[code].items() if isinstance(v, list)}
                dated[code] = {p: v for p, v in kept_dated.items() if v}
            if answer is None:
                late += 1
                continue
            stops_note = ' with stops' if best and all(v[3] for v in best.values()) else ''
            print(f'{code}: {len(best)} of {len(origin["routes"])} routes priced{stops_note}, '
                  f'{len(trips)} round trips ({raw} prices from the API)', flush=True)
    finally:
        # The token refused, say: don't ask about the other airports.
        pool.shutdown(cancel_futures=True)
    if late:
        print(f'{late} airports not asked about after {MAX_MINUTES} minutes: they keep their last prices', file=sys.stderr)
    fresh = sum(len(v) for v in out.values())
    fresh_airports = len(out)
    kept = keep_old(out, old, old_checked, routes, today)
    print(f'{fresh} fresh prices, {kept} kept from the last {KEEP_DAYS} days')
    fresh_returns = sum(len(v) for v in returns.values())
    kept_returns = keep_old_returns(returns, old_returns, routes, today)
    print(f'{fresh_returns} fresh round trips, {kept_returns} kept from the last {KEEP_DAYS} days')
    old_fresh = sum(1 for v in old.values() for f in v.values()
                    if isinstance(f, list) and (len(f) < 5 or f[4] == old_checked))
    if old_fresh and fresh < ALERT_SHARE * old_fresh:
        alert = (f'Only {fresh} fresh prices came back today, against {old_fresh} last time '
                 f'({fresh_airports} airports). Prices kept from the last {KEEP_DAYS} days are still '
                 f'published ({kept}), so the app keeps showing prices. Check the Travelpayouts token '
                 f'and the job log.')
        pathlib.Path('fare_alert.txt').write_text(alert + '\n')
        print(alert, file=sys.stderr)
    total = sum(len(v) for v in out.values())
    if total == 0:
        sys.exit('No fares came back, so fares.json was left as it was.')
    FARES_FILE.write_text(json.dumps({
        'source': 'Travelpayouts (Aviasales) cached prices',
        'checked': datetime.date.today().isoformat(),
        # The exact time, since fares are checked several times a day and the
        # app takes a newer file from the same day by this.
        'updated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'currency': 'SGD',
        'fares': out,
        'returns': returns,
        'dated': dated,
    }, ensure_ascii=False, separators=(',', ':')) + '\n')
    summary = (f'{total} fares from {len(out)} of {len(routes["origins"])} airports'
               f' ({kept} kept from earlier days), {sum(len(v) for v in returns.values())} round trips, '
               f'{sum(len(t) for v in dated.values() for t in v.values())} exact-date round trips')
    pathlib.Path('fare_summary.txt').write_text(summary + '\n')
    print(summary)


if __name__ == '__main__':
    main()
