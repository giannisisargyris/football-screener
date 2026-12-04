"""EuroLeague clubs: official three-letter code -> display name, short label, aliases.

The code is the stable team key (the official API's club code). Aliases help map
bookmaker names (pipe-separated in data/processed/teams.csv). A club the map doesn't
know still works: its name comes from the API, title-cased.
"""

TEAMS = {
    "ASV": ("LDLC ASVEL", "ASVEL", ["ASVEL", "LDLC ASVEL Villeurbanne", "Asvel Lyon-Villeurbanne", "Villeurbanne"]),
    "BAR": ("FC Barcelona", "Barça", ["Barcelona", "FC Barcelona", "Barca"]),
    "BAS": ("Baskonia", "Baskonia", ["Baskonia", "Kosner Baskonia", "Saski Baskonia", "Baskonia Vitoria-Gasteiz"]),
    "BER": ("ALBA Berlin", "ALBA", ["ALBA Berlin", "Alba Berlin"]),
    "BES": ("Besiktas", "Besiktas", ["Besiktas", "Beşiktaş", "Besiktas Fuzul", "Besiktas Istanbul"]),
    "DUB": ("Dubai Basketball", "Dubai", ["Dubai", "Dubai Basketball", "Dubai BC"]),
    "HTA": ("Hapoel Tel Aviv", "Hapoel", ["Hapoel Tel Aviv", "Hapoel IBI Tel Aviv", "Hapoel Tel-Aviv"]),
    "IST": ("Anadolu Efes", "Efes", ["Anadolu Efes", "Efes", "Anadolu Efes Istanbul"]),
    "MAD": ("Real Madrid", "Madrid", ["Real Madrid"]),
    "MCO": ("AS Monaco", "Monaco", ["Monaco", "AS Monaco"]),
    "MIL": ("Olimpia Milano", "Milano", ["Olimpia Milano", "Armani Milan", "EA7 Emporio Armani Milan", "AX Armani Exchange Milan", "Olimpia Milan"]),
    "MUN": ("Bayern Munich", "Bayern", ["Bayern Munich", "FC Bayern Munich", "Bayern Munchen", "Bayern München"]),
    "OLY": ("Olympiacos", "Olympiacos", ["Olympiacos", "Olympiakos", "Olympiacos Piraeus"]),
    "PAM": ("Valencia Basket", "Valencia", ["Valencia", "Valencia Basket"]),
    "PAN": ("Panathinaikos", "Panathinaikos", ["Panathinaikos", "Panathinaikos Athens", "Panathinaikos AKTOR Athens"]),
    "PAR": ("Partizan", "Partizan", ["Partizan", "Partizan Belgrade", "Partizan Mozzart Bet Belgrade"]),
    "PRS": ("Paris Basketball", "Paris", ["Paris", "Paris Basketball"]),
    "RED": ("Crvena Zvezda", "Zvezda", ["Crvena Zvezda", "Red Star", "Red Star Belgrade", "Crvena Zvezda Meridianbet Belgrade"]),
    "TEL": ("Maccabi Tel Aviv", "Maccabi", ["Maccabi Tel Aviv", "Maccabi Playtika Tel Aviv", "Maccabi Rapyd Tel Aviv"]),
    "ULK": ("Fenerbahçe", "Fener", ["Fenerbahce", "Fenerbahçe", "Fenerbahce Beko", "Fenerbahce Beko Istanbul"]),
    "VIR": ("Virtus Bologna", "Virtus", ["Virtus Bologna", "Virtus Segafredo Bologna", "Virtus Olidata Bologna"]),
    "ZAL": ("Žalgiris Kaunas", "Žalgiris", ["Zalgiris", "Zalgiris Kaunas", "Žalgiris"]),
}


def info(code: str, api_name: str = "") -> tuple[str, str, list[str]]:
    if code in TEAMS:
        name, short, aliases = TEAMS[code]
        if api_name and api_name.title() not in aliases:
            aliases = aliases + [api_name.title()]
        return name, short, aliases
    name = api_name.title() if api_name else code
    return name, name.split()[0], [name]
