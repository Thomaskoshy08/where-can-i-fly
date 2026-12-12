"""Airline names for the two-letter airline codes in the route and fare data.

Used by tools/build_routes.py (the airlines on each route) and
tools/update_fares.py (the airline of each cheapest fare).

Where names come from, best first:
1. FIXES below, checked by hand against the routes each code flies today.
2. The route data (airline-route-data, updated weekly from real schedules).
3. Travelpayouts' own airline list (the same company the fares come from),
   downloaded by update_fares.py when it can be reached.
If none of them knows a code, the name is '' and the app leaves the airline
out ("Round trip from S$123" with no "with ..."), rather than showing a
code like "MW" or a wrong name.

Why a hand list: airline codes get reused when an airline closes. The route
data still had old names for some, for example 9G as "9G Rail" (9G is now
Sun PhuQuoc Airways), MI as SilkAir (gone since 2021, MI is now Freebird
Airlines Europe) and KK as Atlasglobal (closed in 2020). When a new wrong
name turns up, add the code here.
"""
import json
import urllib.request

TRAVELPAYOUTS_AIRLINES = 'https://api.travelpayouts.com/data/en/airlines.json'

# Code -> the right name today. '' means we don't know who it is (or it is
# not an airline, like a train or bus code), so the app shows no name.
# Checked 1 Dec 2026 against the routes each code flies in our data.
FIXES = {
    # Old or reused codes in the route data.
    '9G': 'Sun PhuQuoc Airways',  # was "9G Rail"; Vietnamese airline since 2025
    'KK': 'Leav Aviation',  # was Atlasglobal (closed 2020); flies Cologne, Antalya
    'MI': 'Freebird Airlines Europe',  # was SilkAir (merged into Scoot 2021)
    'MY': 'MASwings',  # was MAXjet (closed 2007); flies Sabah and Sarawak
    'ST': 'Air Thanlwin',  # was Germania (closed 2019); flies in Myanmar
    'G5': 'China Express Airlines',  # was Gestair; flies across China
    'WE': 'Parata Air',  # was Thai Smile (merged into Thai 2024); flies in Korea
    '2I': 'Star Perú',  # was 21 Air (a cargo airline); flies from Lima
    'EO': 'Pegas Fly',  # Ikar's brand name
    'TW': "T'way Air",  # spelling
    'JL': 'Japan Airlines',
    # Old names where we can't tell who flies the code today: show no name.
    '4U': '',  # was Germanwings; only listed on Abuja-Lagos
    'UH': '',  # was Atlasjet Ukraine (closed); flies in Uzbekistan
    'XF': '',  # was Vladivostok Air (merged 2013)
    'E2': '',  # was Eurowings Europe; only listed on Haifa routes
    'PP': '',  # "Jet Aviation", a business jet company
    '5E': '',  # "Nok Mini" (closed); only listed in Hawaii
    'NA': '',  # listed as Nesma Airlines, which is NE; flies in Nigeria
    # Codes the fares use that the route data doesn't list (often an
    # airline's own subsidiary flying for it).
    'EC': 'easyJet Europe',
    'DS': 'easyJet Switzerland',
    'FV': 'Rossiya',
    'A5': 'Air France Hop',
    'QP': 'Akasa Air',
    'IU': 'Super Air Jet',
    'BY': 'TUI Airways',
    'KR': 'Cambodia Airways',
    'WX': 'CityJet',
    'TF': 'Braathens Regional Airlines',
    'EH': 'ANA Wings',
    'QK': 'Jazz',
    'YW': 'Air Nostrum',
    'RV': 'Air Canada Rouge',
    'I2': 'Iberia Express',
    'NI': 'Portugália',
    'E6': 'Eurowings Europe',
    '6H': 'Israir',
    'N7': 'Norra',
    'Z0': 'Norse Atlantic UK',
    'JJ': 'LATAM Brasil',
    'RF': 'Aero K',
    'LL': 'Level',
    '2P': 'PAL Express',
    'BL': 'Pacific Airlines',
    'CJ': 'BA CityFlyer',
    'AL': 'Malta Air',
    'RR': 'Buzz',
    'JC': 'Japan Air Commuter',
    'LP': 'LATAM Peru',
    'H8': 'Sky Airline Peru',
    'EA': 'Emerald Airlines',
    'WT': 'Swiftair',
    '0V': 'VASCO',
    '9E': 'Endeavor Air',
    'OO': 'SkyWest Airlines',
    'GV': 'Grant Aviation',
    '1L': 'CitizenPlane',
    'GW': 'GetJet Airlines',
    # Fare codes we can't match to the airline that really flies the route.
    'MW': '',  # Mokulele Airlines is in Hawaii, but these are Ryanair routes
    'X1': '',  # Hahn Air, a ticket seller, not the airline you fly
    'H1': '',  # Hahn Air, as above
}

# Words that mean a code is a train, bus or ferry, not an airline.
_NOT_AIRLINE = ('rail', 'railway', 'train', 'bahn', 'bus', 'ferry', 'coach')


def looks_like_airline(name):
    words = ''.join(ch if ch.isalnum() else ' ' for ch in name.lower()).split()
    return not any(w in _NOT_AIRLINE for w in words)


def travelpayouts_names():
    """Code -> English name from Travelpayouts' airline list, or {} if it
    can't be downloaded (it is a nice-to-have)."""
    try:
        with urllib.request.urlopen(TRAVELPAYOUTS_AIRLINES, timeout=60) as r:
            data = json.loads(r.read().decode('utf-8'))
    except Exception as e:  # noqa: BLE001
        print(f'Travelpayouts airline list not downloaded: {e}')
        return {}
    names = {}
    for a in data if isinstance(data, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get('code'), str):
            continue
        name = (a.get('name_translations') or {}).get('en') or a.get('name')
        if isinstance(name, str) and name.strip():
            names[a['code'].strip().upper()] = name.strip()
    return names


def name_for(code, *sources):
    """The airline name for [code]: FIXES first, then each source dict in
    order. '' when nobody knows it, or the only name is not an airline."""
    code = (code or '').strip().upper()
    if code in FIXES:
        return FIXES[code]
    for source in sources:
        name = (source.get(code) or '').strip()
        if name and name.upper() != code and looks_like_airline(name):
            return name
    return ''
