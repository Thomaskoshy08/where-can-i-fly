#!/usr/bin/env python3
"""Finds what's trending in every city the app flies to, from Wikipedia.

    python3 tools/trending.py                  # every place, writes the file
    python3 tools/trending.py --sample bkk,lhr # a few places, prints only

TikTok and Instagram don't let apps read what is trending, so this uses the
next best open signal: how many people read each place's Wikipedia page.
For every city it looks at the sights within 10 km (the 500 nearest pages) of the centre (museums,
temples, markets, parks, beaches...), counts their page views over the last
30 days, gives a boost to the ones that are rising against the 30 days
before, and keeps the top three. Names in the app's other languages come
from Wikidata. Wikipedia text and data are free to use (CC BY-SA / CC0).

Reads data/places.json (the app's places, pushed here by the app
repository) and writes data/app/v1/trending.json, which the app downloads:

    {"checked": "2026-12-07", "source": ..., "places": {"bkk": ["Wat Arun", ...]},
     "labels": {"ja": {"Wat Arun": "ワット・アルン"}, ...}}

City centres are looked up once found and kept in data/trending_centres.json
(place coordinates in places.json are the airport's). Places with fewer
than two good sights are left out, and the app shows the guide's own list.
When Wikidata is too busy to answer, names already in the file are kept.
Uses only the Python standard library.
"""
import json
import math
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACES = ROOT / 'data' / 'places.json'
CENTRES = ROOT / 'data' / 'trending_centres.json'
OUT = ROOT / 'data' / 'app' / 'v1' / 'trending.json'

WIKI = 'https://en.wikipedia.org/w/api.php'
WIKIDATA = 'https://www.wikidata.org/w/api.php'
# Wikimedia asks automated clients to say who they are.
AGENT = 'GetawhereTrending/1.0 (https://nordviaapps.com/; weekly job)'

# The app's languages (lib/l10n.dart) and their Wikidata codes, best first.
LANGUAGES = {
    'zh_Hans': ['zh-hans', 'zh-cn', 'zh'], 'zh_Hant': ['zh-hant', 'zh-tw', 'zh-hk'],
    'hi': ['hi'], 'id': ['id'], 'ms': ['ms'], 'vi': ['vi'], 'th': ['th'], 'ja': ['ja'], 'ko': ['ko'],
    'es': ['es'], 'fr': ['fr'], 'de': ['de'], 'it': ['it'], 'pt': ['pt'], 'ru': ['ru'], 'ar': ['ar'],
    'tr': ['tr'], 'nl': ['nl'], 'sv': ['sv'], 'nb': ['nb', 'no'], 'da': ['da'], 'fi': ['fi'],
    'pl': ['pl'], 'ur': ['ur'], 'bn': ['bn'], 'he': ['he'],
}

# A sight is kept when its short Wikipedia description has one of these
# words, and none of the words in SKIP.
KEEP = re.compile(
    r'\b(museum|gallery|temple|shrine|pagoda|mosque|church|cathedral|basilica|monastery|palace|castle|fort|'
    r'fortress|citadel|tower|observation|skyscraper|market|bazaar|souk|mall|shopping|park|garden|zoo|aquarium|'
    r'beach|island|bay|lake|waterfall|falls|mountain|hill|volcano|cave|canyon|gorge|river|viewpoint|monument|'
    r'memorial|statue|landmark|square|plaza|bridge|gate|street|promenade|boardwalk|pier|harbour|harbor|'
    r'old town|historic|heritage|ruins|archaeological|amusement|theme park|water park|resort|stadium|arena|'
    r'theatre|theater|opera|concert hall|attraction|national park|reserve|sanctuary|lighthouse|wharf|quarter)\b',
    re.I,
)
SKIP = re.compile(
    r'\b(station|airport|railway|metro|subway|line|school|university|college|hospital|company|embassy|'
    r'district|neighbo(u)?rhood|ward|suburb|village|town in|city in|municipality|constituency|electoral|'
    r'road|highway|expressway|motorway|bus|interchange|office|ministry|headquarters|bank|corporation|'
    r'football club|team|band|album|song|film|novel|person|politician|footballer|disambiguation|'
    r'cemetery|prison|power station|factory|military|air base|parish|apartment|residential|condominium|'
    r'housing|office building|commercial building|mixed-use)\b',
    re.I,
)

# Page titles about something that happened, not a place to visit. Their
# descriptions ("fire at a cathedral in Paris") can pass KEEP. Checked on the
# whole title, so "Hiroshima Peace Memorial Museum" and "War Remnants Museum" stay.
EVENT = re.compile(
    r'^(19|20)\d\d\b|'
    r'^((first|second|third) )?(battle|siege|raid|murder|killing|death|assassination|attack|bombing|sinking|lynching|demolition) (of|at|on)\b|'
    r'\b(murders?|killings?|shootings?|bombings?|massacres?|attacks?|stabbings?|assassination|lynchings?|'
    r'kidnapping|hijacking|disaster|collapse|explosion|crash|(?-i:fire)|flood|earthquake|spill|incident|accident|arson|'
    r'riots?|protests?|raid)$',
    re.I,
)


# Page titles about an organisation, an area or a site nobody visits for fun.
NOT_A_SIGHT = re.compile(
    r'\b(metropolitan area|county|association|fellowship|park service|slave market|school|nuclear .*station|'
    r'power (plant|station))$',
    re.I,
)


def get(url, params, tries=5):
    params = {**params, 'format': 'json', 'formatversion': '2'}
    # Steps aside while Wikipedia's databases are behind. Not for Wikidata: its
    # lag also counts its search service, which only edits add to, and it was
    # "too busy" for hours on two Sundays running. We only read about 50 pages.
    if url != WIKIDATA:
        params['maxlag'] = '5'
    req = urllib.request.Request(url + '?' + urllib.parse.urlencode(params), headers={'User-Agent': AGENT})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode('utf-8'))
            if data.get('error', {}).get('code') == 'maxlag':
                raise OSError('maxlag')
            return data
        except Exception as e:  # network blips, 429, maxlag
            if i == tries - 1:
                print(f'  gave up on {params.get("titles") or params.get("ggscoord") or params.get("ids")}: {e}')
                return {}
            time.sleep(5 * (i + 1))
    return {}


def km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


SETTLEMENT = re.compile(
    r'\b(city|town|village|municipality|borough|capital|county|county seat|commune|settlement|community|'
    r'census-designated place|township|district|locality|island|suburb|prefecture)\b',
    re.I,
)


def plain(name):
    """"Fort-de-France" and "Fort De France" -> "fort de france", for comparing names."""
    name = unicodedata.normalize('NFKD', name.lower())
    return ' '.join(re.sub(r'[^\w\s]|_', ' ', ''.join(c for c in name if not unicodedata.combining(c))).split())


def nearby_town(place):
    """The nearest town of this name within 80 km of the airport, or None.

    Finds places whose name alone is ambiguous or means somewhere else on
    Wikipedia: "Manchester" for the airport in New Hampshire.
    """
    airport = (place['lat'], place['lon'])
    name = re.split(r'[/(]', place['name'])[0].strip()
    data = get(WIKI, {'action': 'query', 'generator': 'search', 'gsrnamespace': '0', 'gsrlimit': '50',
                      'gsrsearch': f'intitle:"{name}" nearcoord:80km,{airport[0]},{airport[1]}',
                      'prop': 'coordinates|description', 'colimit': 'max'})
    found = []
    for page in data.get('query', {}).get('pages', []):
        c = (page.get('coordinates') or [None])[0]
        if c and plain(label(page['title'])) == plain(name) and SETTLEMENT.search(page.get('description', '')):
            found.append((km(airport, (c['lat'], c['lon'])), c))
    if not found:
        return None
    c = min(found, key=lambda f: f[0])[1]
    return [round(c['lat'], 4), round(c['lon'], 4)]


def centre(place):
    """The city centre from its Wikipedia page, or the airport if not found."""
    airport = (place['lat'], place['lon'])
    for title in (place['name'], f"{place['name']}, {place['country']}"):
        data = get(WIKI, {'action': 'query', 'titles': title, 'redirects': '1', 'prop': 'coordinates|pageprops',
                          'ppprop': 'disambiguation'})
        for page in data.get('query', {}).get('pages', []):
            c = (page.get('coordinates') or [None])[0]
            if c and 'disambiguation' not in page.get('pageprops', {}) and km(airport, (c['lat'], c['lon'])) < 80:
                return [round(c['lat'], 4), round(c['lon'], 4)]
    return nearby_town(place) or [place['lat'], place['lon']]


def query_all(params, rounds=20):
    """Every page of a query, following "continue"."""
    pages = {}
    for _ in range(rounds):
        data = get(WIKI, params)
        for page in data.get('query', {}).get('pages', []):
            old = pages.setdefault(page['title'], {})
            for k, v in page.items():
                if k == 'pageviews':
                    old['pageviews'] = {**old.get('pageviews', {}), **(v or {})}
                elif v:
                    old[k] = v
        if 'continue' not in data:
            break
        params = {**params, **data['continue']}
    return pages


def candidates(place, at):
    """Sights near [at]: title -> (description, wikidata id, daily views)."""
    # First the 500 nearest pages and what they are (two or three requests),
    # then page views for the sights among them only.
    near = query_all({
        'action': 'query', 'generator': 'geosearch', 'ggscoord': f'{at[0]}|{at[1]}', 'ggsradius': '10000',
        'ggslimit': '500', 'ggsnamespace': '0', 'prop': 'description|pageprops',
        'ppprop': 'wikibase_item|disambiguation',
    })
    city = plain(place['name'])
    sights = {}
    for t, page in near.items():
        desc = page.get('description', '')
        qid = page.get('pageprops', {}).get('wikibase_item')
        if not desc or not qid or plain(label(t)) == city or EVENT.search(t) or NOT_A_SIGHT.search(label(t)):
            continue
        if SKIP.search(desc) or not KEEP.search(desc + ' ' + t):
            continue
        sights[t] = (desc, qid)
    titles = list(sights)
    views = {}
    for i in range(0, len(titles), 50):
        got = query_all({'action': 'query', 'titles': '|'.join(titles[i:i + 50]), 'prop': 'pageviews',
                         'pvipdays': '60'})
        views.update({t: p.get('pageviews', {}) for t, p in got.items()})
    return {t: (d, q, views.get(t, {})) for t, (d, q) in sights.items()}


def score(views):
    days = sorted(views)
    counts = [views[d] or 0 for d in days]
    recent, before = sum(counts[-30:]), sum(counts[:-30])
    if recent < 300:
        return 0
    rising = max(0.5, min(3.0, (recent + 200) / (before + 200)))
    return recent * rising


def label(title):
    """"Wat Arun (Bangkok)" or "Jama Masjid, Delhi" -> "Wat Arun", "Jama Masjid"."""
    return re.sub(r'(\s*\([^)]*\)|,\s[^,]+)$', '', title)


def labels_for(qids):
    """Wikidata id -> {app language: name}."""
    out = {}
    wanted = sorted({c for codes in LANGUAGES.values() for c in codes})
    qids = list(qids)
    failed = 0
    for i in range(0, len(qids), 50):
        data = get(WIKIDATA, {'action': 'wbgetentities', 'ids': '|'.join(qids[i:i + 50]), 'props': 'labels',
                              'languages': '|'.join(wanted)})
        failed = 0 if data.get('entities') else failed + 1
        if failed == 3:  # each failure already waited and retried for a while
            print('::warning::Wikidata is not answering, so sights keep the translated names from last time.')
            break
        for qid, entity in data.get('entities', {}).items():
            names = {k: v['value'] for k, v in entity.get('labels', {}).items()}
            out[qid] = {}
            for lang, codes in LANGUAGES.items():
                name = next((names[c] for c in codes if c in names), None)
                if name:
                    out[qid][lang] = name
        time.sleep(0.5)
    return out


def build_labels(picked_qids, names, old):
    """App language -> {English name: translated name}, for the picked sights.

    [names] is what Wikidata answered. A sight it gave no answer for keeps
    its names from [old], the labels in the last published file.
    """
    labels = {}
    for english, qid in picked_qids.items():
        if qid in names:
            found = names[qid]
        else:
            found = {lang: table[english] for lang, table in old.items() if english in table}
        for lang, name in found.items():
            if name != english:
                labels.setdefault(lang, {})[english] = name
    return labels


def main():
    sample = None
    if '--sample' in sys.argv:
        sample = sys.argv[sys.argv.index('--sample') + 1].split(',')
    places = json.loads(PLACES.read_text(encoding='utf-8'))['places']
    centres = json.loads(CENTRES.read_text(encoding='utf-8')) if CENTRES.exists() else {}
    ids = sample or sorted(places)
    trending, picked_qids = {}, {}
    for n, pid in enumerate(ids, 1):
        place = places.get(pid)
        if not place:
            print(f'{pid}: not a place')
            continue
        # Not looked up yet, or no centre was found and the airport stood in.
        if pid not in centres or km(centres[pid], (place['lat'], place['lon'])) < 0.2:
            centres[pid] = centre(place)
            if sample:
                print(f'  {pid} centre: {centres[pid]}, '
                      f'{km(centres[pid], (place["lat"], place["lon"])):.1f} km from the airport')
        ranked = sorted(
            ((score(v), t, qid) for t, (_, qid, v) in candidates(place, centres[pid]).items()),
            reverse=True,
        )
        # Two sights can share a short name ("Aspen Mountain (Colorado)" and
        # "Aspen Mountain (ski area)"): only the more popular one is shown.
        top = []
        for s, t, qid in ranked:
            if s > 0 and label(t) not in [label(x) for x, _ in top]:
                top.append((t, qid))
        top = top[:3]
        if len(top) >= 2:
            trending[pid] = [label(t) for t, _ in top]
            for t, qid in top:
                picked_qids[label(t)] = qid
        if sample or n % 100 == 0:
            print(f'{n}/{len(ids)} {pid} {place["name"]}: {trending.get(pid, "too few sights, guide list stays")}')
        time.sleep(0.2)

    names = labels_for(set(picked_qids.values()))
    old = json.loads(OUT.read_text(encoding='utf-8')).get('labels', {}) if OUT.exists() else {}
    labels = build_labels(picked_qids, names, old)
    if sample:
        for lang in ('ja', 'zh_Hans', 'th'):
            print(lang, dict(list(labels.get(lang, {}).items())[:6]))
        return
    if len(trending) < len(places) * 0.3:
        sys.exit(f'Only {len(trending)} of {len(places)} places have trending sights, which looks wrong. '
                 'Kept the previous file.')
    CENTRES.write_text(json.dumps(centres, sort_keys=True, separators=(',', ':')) + '\n', encoding='utf-8')
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        'checked': date.today().isoformat(),
        'source': 'Wikipedia page views of sights within 10 km, last 30 days, rising ones first (tools/trending.py)',
        'places': dict(sorted(trending.items())),
        'labels': {k: dict(sorted(v.items())) for k, v in sorted(labels.items())},
    }, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    print(f'{len(trending)} of {len(places)} places have trending sights.')


if __name__ == '__main__':
    main()
