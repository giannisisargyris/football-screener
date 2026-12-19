"""Configuration for the UEFA club competitions (Champions League, Europa League, Conference League).

Source: open-matchday (https://github.com/oladeeayo/open-matchday), the same daily feed the
domestic leagues use. For the European competitions it carries scores and goal minutes only
(no shots, corners or cards), so the European tabs are goals-based.

A club only plays five to eight European matches, so the strength model also reads every club's
domestic league results from the same source and links the leagues through the European
results (see model_europe.py).

TEAMS: European competition name -> (team_key, short code, domestic folder, domestic name, country).
Clubs whose league open-matchday does not carry have folder None: they are rated from their
European matches and their country's coefficient alone. Add new clubs here when the knockout
draw or next season brings them in; build_europe.py stops with the missing names.
"""

OM_BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"

COMPS = {
    "ucl": {"name": "Champions League", "om": "UEFA_1_champions-league", "level": 3},
    "uel": {"name": "Europa League", "om": "UEFA_1_europa-league", "level": 2},
    "uecl": {"name": "Conference League", "om": "UEFA_1_conference-league", "level": 1},
}

# Approximate UEFA association coefficients (five-season totals, autumn 2026). Only used as a
# prior for how strong each country's league is; the model fits how much weight it gets and
# corrects each league from the European results.
COUNTRY_COEF = {
    "ENG": 115, "ITA": 98, "ESP": 92, "GER": 87, "FRA": 78, "POR": 64, "NED": 63, "BEL": 56,
    "TUR": 47, "CZE": 46, "GRE": 43, "POL": 41, "NOR": 40, "DEN": 37, "SUI": 35, "AUT": 33,
    "ISR": 32, "SCO": 32, "CYP": 31, "SWE": 29, "CRO": 28, "SRB": 28, "SVN": 26, "HUN": 25,
    "UKR": 24, "ROU": 24, "AZE": 22, "BUL": 22, "SVK": 21, "RUS": 20, "ARM": 18, "KAZ": 17,
    "BIH": 16, "LAT": 15, "FIN": 15, "IRL": 15, "LTU": 14, "ISL": 14, "GEO": 13, "ALB": 13,
    "MKD": 11, "WAL": 9, "AND": 8, "GIB": 7,
    "POR2": 20,  # Portuguese second division (a cup winner can come from there)
}

# Domestic first divisions read for the strength model (open-matchday folder -> display name)
DOMESTIC = {
    "ENG_1_premier-league": "Premier League", "ESP_1_la-liga": "La Liga", "GER_1_bundesliga": "Bundesliga",
    "ITA_1_serie-a": "Serie A", "FRA_1_ligue-1": "Ligue 1", "POR_1_primeira-liga": "Primeira Liga",
    "NED_1_eredivisie": "Eredivisie", "BEL_1_pro-league": "Belgian Pro League", "TUR_1_super-lig": "Süper Lig",
    "GRE_1_super-league": "Super League Greece", "SCO_1_premiership": "Scottish Premiership",
    "AUT_1_bundesliga": "Austrian Bundesliga", "SUI_1_super-league": "Swiss Super League",
    "DEN_1_superliga": "Danish Superliga", "NOR_1_eliteserien": "Eliteserien", "SWE_1_allsvenskan": "Allsvenskan",
    "CZE_1_chance-liga": "Czech Chance Liga", "POL_1_ekstraklasa": "Ekstraklasa", "CRO_1_hnl": "HNL",
    "CYP_1_first-division": "Cyprus League", "ISR_1_premier-league": "Israeli Premier League",
    "HUN_1_nb-i": "NB I", "UKR_1_premier-league": "Ukrainian Premier League", "ROU_1_liga-1": "Liga I",
    "BUL_1_efbet-liga": "efbet Liga", "SVK_1_nike-liga": "Nike Liga", "SVN_1_prva-liga": "Prva Liga",
    "KAZ_1_premier-league": "Kazakhstan Premier League", "FIN_1_veikkausliiga": "Veikkausliiga",
    "IRE_1_premier-division": "League of Ireland", "ISL_1_besta-deild-karla": "Besta deild",
    "MKD_1_1-mfl": "1. MFL", "WAL_1_cymru-premier": "Cymru Premier", "RUS_1_premier-liga": "Russian Premier Liga",
    "POR_2_liga-portugal-2": "Liga Portugal 2",
}
FOLDER_COUNTRY = {f: f.split("_")[0] for f in DOMESTIC}
FOLDER_COUNTRY.update({"IRE_1_premier-division": "IRL", "POR_2_liga-portugal-2": "POR2"})
# leagues that also have their own tab in the app: folder -> app league key
APP_LEAGUE = {"ENG_1_premier-league": "epl", "ESP_1_la-liga": "laliga", "GER_1_bundesliga": "bundesliga",
              "ITA_1_serie-a": "seriea", "FRA_1_ligue-1": "ligue1"}

E, S, G, I, F = "ENG_1_premier-league", "ESP_1_la-liga", "GER_1_bundesliga", "ITA_1_serie-a", "FRA_1_ligue-1"
P, N, B, T, GR = "POR_1_primeira-liga", "NED_1_eredivisie", "BEL_1_pro-league", "TUR_1_super-lig", "GRE_1_super-league"

TEAMS = {
    # England
    "Arsenal": ("arsenal", "ARS", E, "Arsenal", "ENG"), "Aston Villa": ("aston-villa", "AVL", E, "Aston Villa", "ENG"),
    "Liverpool": ("liverpool", "LIV", E, "Liverpool", "ENG"), "Man City": ("man-city", "MCI", E, "Man City", "ENG"),
    "Man Utd": ("man-utd", "MUN", E, "Man Utd", "ENG"), "Bournemouth": ("bournemouth", "BOU", E, "Bournemouth", "ENG"),
    "Crystal Palace": ("crystal-palace", "CRY", E, "Crystal Palace", "ENG"), "Sunderland": ("sunderland", "SUN", E, "Sunderland", "ENG"),
    "Brighton": ("brighton", "BHA", E, "Brighton", "ENG"),
    # Spain
    "Atleti": ("atletico-madrid", "ATM", S, "Atlético de Madrid", "ESP"), "Barcelona": ("barcelona", "BAR", S, "FC Barcelona", "ESP"),
    "Real Betis": ("real-betis", "BET", S, "Real Betis", "ESP"), "Real Madrid": ("real-madrid", "RMA", S, "Real Madrid", "ESP"),
    "Villarreal": ("villarreal", "VIL", S, "Villarreal CF", "ESP"), "Celta": ("celta-vigo", "CEL", S, "Celta", "ESP"),
    "Real Sociedad": ("real-sociedad", "RSO", S, "Real Sociedad", "ESP"), "Getafe": ("getafe", "GET", S, "Getafe CF", "ESP"),
    # Germany
    "B. Dortmund": ("dortmund", "BVB", G, "Borussia Dortmund", "GER"), "Bayern München": ("bayern-munich", "FCB", G, "FC Bayern München", "GER"),
    "Leipzig": ("rb-leipzig", "RBL", G, "RB Leipzig", "GER"), "Stuttgart": ("stuttgart", "VFB", G, "VfB Stuttgart", "GER"),
    "Hoffenheim": ("hoffenheim", "TSG", G, "TSG Hoffenheim", "GER"), "Leverkusen": ("leverkusen", "B04", G, "Bayer 04 Leverkusen", "GER"),
    "Freiburg": ("freiburg", "SCF", G, "SC Freiburg", "GER"),
    # Italy
    "Como": ("como", "COM", I, "Como", "ITA"), "Inter": ("inter", "INT", I, "Internazionale", "ITA"),
    "Napoli": ("napoli", "NAP", I, "Napoli", "ITA"), "Roma": ("roma", "ROM", I, "Roma", "ITA"),
    "Juventus": ("juventus", "JUV", I, "Juventus", "ITA"), "Milan": ("milan", "MIL", I, "Milan", "ITA"),
    "Atalanta": ("atalanta", "ATA", I, "Atalanta", "ITA"),
    # France
    "Lens": ("lens", "RCL", F, "RC Lens", "FRA"), "Lille": ("lille", "LIL", F, "LOSC Lille", "FRA"),
    "Paris": ("psg", "PSG", F, "Paris Saint-Germain", "FRA"), "Lyon": ("lyon", "OL", F, "Olympique Lyonnais", "FRA"),
    "Marseille": ("marseille", "OM", F, "Olympique de Marseille", "FRA"), "Rennes": ("rennes", "REN", F, "Stade Rennais FC", "FRA"),
    "Monaco": ("monaco", "ASM", F, "AS Monaco", "FRA"),
    # Portugal
    "Porto": ("porto", "FCP", P, "FC Porto", "POR"), "Sporting CP": ("sporting-cp", "SCP", P, "Sporting CP", "POR"),
    "Benfica": ("benfica", "SLB", P, "SL Benfica", "POR"), "Braga": ("braga", "SCB", P, "SC Braga", "POR"),
    "Torreense": ("torreense", "TOR", "POR_2_liga-portugal-2", "Torreense", "POR"),
    # Netherlands
    "Feyenoord": ("feyenoord", "FEY", N, "Feyenoord", "NED"), "PSV": ("psv", "PSV", N, "PSV", "NED"),
    "AZ Alkmaar": ("az-alkmaar", "AZ", N, "AZ", "NED"), "N.E.C.": ("nec-nijmegen", "NEC", N, "N.E.C. Nijmegen", "NED"),
    "Ajax": ("ajax", "AJX", N, "Ajax", "NED"), "Twente": ("twente", "TWE", N, "FC Twente", "NED"),
    # Belgium
    "Club Brugge": ("club-brugge", "CLU", B, "Club Brugge", "BEL"), "Anderlecht": ("anderlecht", "AND", B, "Anderlecht", "BEL"),
    "Union SG": ("union-sg", "USG", B, "Union St.-Gilloise", "BEL"), "Gent": ("gent", "GNT", B, "KAA Gent", "BEL"),
    "Sint-Truidense": ("sint-truiden", "STV", B, "Sint-Truidense", "BEL"),
    # Turkey
    "Fenerbahçe": ("fenerbahce", "FB", T, "Fenerbahçe", "TUR"), "Galatasaray": ("galatasaray", "GS", T, "Galatasaray", "TUR"),
    "Besiktas": ("besiktas", "BJK", T, "Besiktas", "TUR"), "Trabzonspor": ("trabzonspor", "TS", T, "Trabzonspor", "TUR"),
    # Greece
    "AEK Athens": ("aek-athens", "AEK", GR, "AEK Athens", "GRE"), "OFI Crete": ("ofi-crete", "OFI", GR, "OFI Crete", "GRE"),
    "Olympiacos": ("olympiacos", "OLY", GR, "Olympiacos", "GRE"), "Panathinaikos": ("panathinaikos", "PAO", GR, "Panathinaikos", "GRE"),
    # rest of Europe
    "LASK": ("lask", "LASK", "AUT_1_bundesliga", "LASK", "AUT"), "Salzburg": ("salzburg", "RBS", "AUT_1_bundesliga", "Salzburg", "AUT"),
    "Sturm Graz": ("sturm-graz", "STU", "AUT_1_bundesliga", "Sturm Graz", "AUT"),
    "Bodø/Glimt": ("bodo-glimt", "BOD", "NOR_1_eliteserien", "Bodo/Glimt", "NOR"), "Viking": ("viking", "VIK", "NOR_1_eliteserien", "Viking", "NOR"),
    "Lillestrøm": ("lillestrom", "LSK", "NOR_1_eliteserien", "Lillestrom", "NOR"), "Brann": ("brann", "BRA", "NOR_1_eliteserien", "Brann", "NOR"),
    "S. Bratislava": ("slovan-bratislava", "SLO", "SVK_1_nike-liga", "Slovan Bratislava", "SVK"),
    "Shakhtar": ("shakhtar", "SHA", "UKR_1_premier-league", "Shakhtar Donetsk", "UKR"),
    "Slavia Praha": ("slavia-praha", "SLA", "CZE_1_chance-liga", "Slavia Prague", "CZE"),
    "Sparta Praha": ("sparta-praha", "SPA", "CZE_1_chance-liga", "Sparta Prague", "CZE"),
    "Viktoria Plzen": ("viktoria-plzen", "PLZ", "CZE_1_chance-liga", "Plzen", "CZE"),
    "Jablonec": ("jablonec", "JAB", "CZE_1_chance-liga", "Jablonec", "CZE"),
    "Celtic": ("celtic", "CLT", "SCO_1_premiership", "Celtic", "SCO"), "Hearts": ("hearts", "HEA", "SCO_1_premiership", "Heart of Midlothian", "SCO"),
    "Celje": ("celje", "CEJ", "SVN_1_prva-liga", "Celje", "SVN"),
    "Ferencváros": ("ferencvaros", "FTC", "HUN_1_nb-i", "Ferencvaros", "HUN"),
    "GNK Dinamo": ("dinamo-zagreb", "DZG", "CRO_1_hnl", "Din. Zagreb", "CRO"), "Hajduk Split": ("hajduk-split", "HAJ", "CRO_1_hnl", "Hajduk Split", "CRO"),
    "H. Beer-Sheva": ("hapoel-beer-sheva", "HBS", "ISR_1_premier-league", "H. Beer Sheva", "ISR"),
    "Jagiellonia": ("jagiellonia", "JAG", "POL_1_ekstraklasa", "Jagiellonia", "POL"), "Lech Poznan": ("lech-poznan", "LPO", "POL_1_ekstraklasa", "Lech Poznan", "POL"),
    "Levski Sofia": ("levski-sofia", "LEV", "BUL_1_efbet-liga", "Levski Sofia", "BUL"), "CSKA Sofia": ("cska-sofia", "CSK", "BUL_1_efbet-liga", "CSKA Sofia", "BUL"),
    "Omonia": ("omonia", "OMO", "CYP_1_first-division", "Omonia", "CYP"), "Pafos": ("pafos", "PAF", "CYP_1_first-division", "Pafos", "CYP"),
    "Aarhus": ("aarhus", "AGF", "DEN_1_superliga", "Aarhus", "DEN"), "Copenhagen": ("copenhagen", "FCK", "DEN_1_superliga", "FC Copenhagen", "DEN"),
    "Midtjylland": ("midtjylland", "FCM", "DEN_1_superliga", "Midtjylland", "DEN"), "Nordsjælland": ("nordsjaelland", "FCN", "DEN_1_superliga", "Nordsjaelland", "DEN"),
    "Mjällby": ("mjallby", "MJA", "SWE_1_allsvenskan", "Mjallby", "SWE"),
    "Lugano": ("lugano", "LUG", "SUI_1_super-league", "Lugano", "SUI"), "Thun": ("thun", "THU", "SUI_1_super-league", "Thun", "SUI"),
    "Kairat Almaty": ("kairat-almaty", "KAI", "KAZ_1_premier-league", "Kairat Almaty", "KAZ"),
    "KuPS Kuopio": ("kups", "KUP", "FIN_1_veikkausliiga", "KuPS", "FIN"),
    "U. Craiova": ("universitatea-craiova", "UCV", "ROU_1_liga-1", "Univ. Craiova", "ROU"),
    # leagues open-matchday does not carry
    "Sabah": ("sabah", "SAB", None, None, "AZE"), "Ararat-Armenia": ("ararat-armenia", "ARA", None, None, "ARM"),
    "Crvena Zvezda": ("crvena-zvezda", "CZV", None, None, "SRB"), "Egnatia": ("egnatia", "EGN", None, None, "ALB"),
    "Borac": ("borac-banja-luka", "BOR", None, None, "BIH"), "Iberia Tbilisi": ("iberia-1999", "IBE", None, None, "GEO"),
    "Inter Escaldes": ("inter-escaldes", "IES", None, None, "AND"), "Kauno Žalgiris": ("kauno-zalgiris", "KZA", None, None, "LTU"),
    "L. Red Imps": ("lincoln-red-imps", "LRI", None, None, "GIB"), "Riga": ("riga-fc", "RIG", None, None, "LAT"),
}
# Other spellings of TEAMS names in open-matchday's UEFA files. Since Dec 2026 it merges two feeds
# (fixturedl and espn), so many matches appear twice under different names; build_europe.read() maps
# these and drops the duplicates.
ALIASES = {
    "Bayern Munich": "Bayern München", "Fenerbahce": "Fenerbahçe", "Sabah FK": "Sabah", "Slavia Prague": "Slavia Praha",
    "Sparta Prague": "Sparta Praha", "FC Porto": "Porto", "Stade Rennais": "Rennes", "AFC Bournemouth": "Bournemouth",
    "Lillestrom": "Lillestrøm", "RB Salzburg": "Salzburg", "F.C. København": "Copenhagen", "Iberia 1999": "Iberia Tbilisi",
    "Mjällby AIF": "Mjällby", "Red Star Belgrade": "Crvena Zvezda",
}
DISPLAY = {"Atleti": "Atlético Madrid", "B. Dortmund": "Borussia Dortmund", "Leipzig": "RB Leipzig", "Paris": "Paris Saint-Germain",
           "S. Bratislava": "Slovan Bratislava", "Slavia Praha": "Slavia Prague", "Sparta Praha": "Sparta Prague",
           "GNK Dinamo": "Dinamo Zagreb", "H. Beer-Sheva": "Hapoel Beer-Sheva", "L. Red Imps": "Lincoln Red Imps",
           "U. Craiova": "Universitatea Craiova", "Man City": "Manchester City", "Man Utd": "Manchester United",
           "Inter": "Inter Milan", "Borac": "Borac Banja Luka", "Shakhtar": "Shakhtar Donetsk", "Union SG": "Union Saint-Gilloise",
           "N.E.C.": "NEC Nijmegen", "Riga": "Riga FC", "Kauno Žalgiris": "Kauno Žalgiris", "KuPS Kuopio": "KuPS"}
