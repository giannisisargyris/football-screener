"""League configuration for the non-Premier-League pipeline.

Sources
  - open-matchday (https://github.com/oladeeayo/open-matchday): 2026/27 results,
    fixtures and goal minutes, refreshed daily at 00:00 UTC. Free for
    non-commercial use with attribution.
  - Club-Football-Match-Data by Adam Gabor (https://github.com/xgabora/Club-Football-Match-Data),
    compiled from football-data.co.uk: 2024/25 and 2025/26 history for training.

Both give shots, shots on target, fouls, corners and cards, plus half-time scores.
Neither has xG, possession, passes or tackles, so those features exist only for
the Premier League (which uses FPL Core Insights).

Each team: open-matchday name -> (team_key, history name in Club-Football-Match-Data, short code)
"""

OM_BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
HIST_URL = "https://raw.githubusercontent.com/xgabora/Club-Football-Match-Data/main/data/Matches.csv"

LEAGUES = {
    "championship": {
        "name": "Championship", "om": "ENG_2_championship", "div": "E1", "matches_per_round": 12,
        "corners_by_half": False,  # the feed has them for about 3% of matches, too few to show
        "teams": {
            "Birmingham City": ("birmingham-city", "Birmingham", "BIR"),
            "Blackburn Rovers": ("blackburn-rovers", "Blackburn", "BLB"),
            "Bolton Wanderers": ("bolton-wanderers", "Bolton", "BOL"),
            "Bristol City": ("bristol-city", "Bristol City", "BRC"),
            "Burnley": ("burnley", "Burnley", "BUR"),
            "Cardiff City": ("cardiff-city", "Cardiff", "CAR"),
            "Charlton Athletic": ("charlton-athletic", "Charlton", "CHA"),
            "Derby County": ("derby-county", "Derby", "DER"),
            "Lincoln City": ("lincoln-city", "Lincoln", "LIN"),
            "Middlesbrough": ("middlesbrough", "Middlesbrough", "MID"),
            "Millwall": ("millwall", "Millwall", "MIL"),
            "Norwich City": ("norwich-city", "Norwich", "NOR"),
            "Portsmouth": ("portsmouth", "Portsmouth", "POR"),
            "Preston North End": ("preston-north-end", "Preston", "PNE"),
            "Queens Park Rangers": ("queens-park-rangers", "QPR", "QPR"),
            "Sheffield United": ("sheffield-united", "Sheffield United", "SHU"),
            "Southampton": ("southampton", "Southampton", "SOU"),
            "Stoke City": ("stoke-city", "Stoke", "STK"),
            "Swansea City": ("swansea-city", "Swansea", "SWA"),
            "Watford": ("watford", "Watford", "WAT"),
            "West Bromwich Albion": ("west-bromwich-albion", "West Brom", "WBA"),
            "West Ham United": ("west-ham-united", "West Ham", "WHU"),
            "Wolverhampton Wanderers": ("wolverhampton-wanderers", "Wolves", "WOL"),
            "Wrexham": ("wrexham", "Wrexham", "WRE"),
        },
    },
    "laliga": {
        "name": "La Liga", "om": "ESP_1_la-liga", "div": "SP1",
        "teams": {
            "Athletic Club": ("athletic-club", "Ath Bilbao", "ATH"),
            "Atlético de Madrid": ("atletico-madrid", "Ath Madrid", "ATM"),
            "CA Osasuna": ("osasuna", "Osasuna", "OSA"),
            "Celta": ("celta-vigo", "Celta", "CEL"),
            "Deportivo Alavés": ("alaves", "Alaves", "ALA"),
            "Elche CF": ("elche", "Elche", "ELC"),
            "FC Barcelona": ("barcelona", "Barcelona", "BAR"),
            "Getafe CF": ("getafe", "Getafe", "GET"),
            "Levante UD": ("levante", "Levante", "LEV"),
            "Málaga CF": ("malaga", "Malaga", "MAL"),
            "R. Racing Club": ("racing-santander", "Santander", "RAC"),
            "RC Deportivo": ("deportivo-la-coruna", "La Coruna", "DEP"),
            "RCD Espanyol de Barcelona": ("espanyol", "Espanol", "ESP"),
            "Rayo Vallecano": ("rayo-vallecano", "Vallecano", "RAY"),
            "Real Betis": ("real-betis", "Betis", "BET"),
            "Real Madrid": ("real-madrid", "Real Madrid", "RMA"),
            "Real Sociedad": ("real-sociedad", "Sociedad", "RSO"),
            "Sevilla FC": ("sevilla", "Sevilla", "SEV"),
            "Valencia CF": ("valencia", "Valencia", "VAL"),
            "Villarreal CF": ("villarreal", "Villarreal", "VIL"),
        },
    },
    "bundesliga": {
        "name": "Bundesliga", "om": "GER_1_bundesliga", "div": "D1",
        "teams": {
            "1. FC Köln": ("koln", "FC Koln", "KOE"),
            "1. FC Union Berlin": ("union-berlin", "Union Berlin", "FCU"),
            "1. FSV Mainz 05": ("mainz", "Mainz", "M05"),
            "Bayer 04 Leverkusen": ("leverkusen", "Leverkusen", "B04"),
            "Borussia Dortmund": ("dortmund", "Dortmund", "BVB"),
            "Borussia Mönchengladbach": ("monchengladbach", "M'gladbach", "BMG"),
            "Eintracht Frankfurt": ("eintracht-frankfurt", "Ein Frankfurt", "SGE"),
            "FC Augsburg": ("augsburg", "Augsburg", "FCA"),
            "FC Bayern München": ("bayern-munich", "Bayern Munich", "FCB"),
            "FC Schalke 04": ("schalke", "Schalke 04", "S04"),
            "Hamburger SV": ("hamburg", "Hamburg", "HSV"),
            "RB Leipzig": ("rb-leipzig", "RB Leipzig", "RBL"),
            "SC Freiburg": ("freiburg", "Freiburg", "SCF"),
            "SC Paderborn 07": ("paderborn", "Paderborn", "SCP"),
            "SV 07 Elversberg": ("elversberg", "Elversberg", "SVE"),
            "SV Werder Bremen": ("werder-bremen", "Werder Bremen", "SVW"),
            "TSG Hoffenheim": ("hoffenheim", "Hoffenheim", "TSG"),
            "VfB Stuttgart": ("stuttgart", "Stuttgart", "VFB"),
        },
        "hist_aliases": {"MGladbach": "M'gladbach"},
    },
    "seriea": {
        "name": "Serie A", "om": "ITA_1_serie-a", "div": "I1",
        "teams": {
            "Atalanta": ("atalanta", "Atalanta", "ATA"), "Bologna": ("bologna", "Bologna", "BOL"),
            "Cagliari": ("cagliari", "Cagliari", "CAG"), "Como": ("como", "Como", "COM"),
            "Fiorentina": ("fiorentina", "Fiorentina", "FIO"), "Frosinone": ("frosinone", "Frosinone", "FRO"),
            "Genoa": ("genoa", "Genoa", "GEN"), "Internazionale": ("inter", "Inter", "INT"),
            "Juventus": ("juventus", "Juventus", "JUV"), "Lazio": ("lazio", "Lazio", "LAZ"),
            "Lecce": ("lecce", "Lecce", "LEC"), "Milan": ("milan", "Milan", "MIL"),
            "Monza": ("monza", "Monza", "MON"), "Napoli": ("napoli", "Napoli", "NAP"),
            "Parma": ("parma", "Parma", "PAR"), "Roma": ("roma", "Roma", "ROM"),
            "Sassuolo": ("sassuolo", "Sassuolo", "SAS"), "Torino": ("torino", "Torino", "TOR"),
            "Udinese": ("udinese", "Udinese", "UDI"), "Venezia": ("venezia", "Venezia", "VEN"),
        },
    },
    "ligue1": {
        "name": "Ligue 1", "om": "FRA_1_ligue-1", "div": "F1",
        "teams": {
            "AJ Auxerre": ("auxerre", "Auxerre", "AUX"), "AS Monaco": ("monaco", "Monaco", "MON"),
            "Angers SCO": ("angers", "Angers", "ANG"), "Estac Troyes": ("troyes", "Troyes", "TRO"), "ESTAC Troyes": ("troyes", "Troyes", "TRO"),
            "FC Lorient": ("lorient", "Lorient", "LOR"), "Havre Athletic Club": ("le-havre", "Le Havre", "HAC"),
            "LOSC Lille": ("lille", "Lille", "LIL"), "Le Mans FC": ("le-mans", "Le Mans", "LMS"),
            "OGC Nice": ("nice", "Nice", "NIC"), "Olympique Lyonnais": ("lyon", "Lyon", "OL"),
            "Olympique de Marseille": ("marseille", "Marseille", "OM"), "Paris FC": ("paris-fc", "Paris FC", "PFC"),
            "Paris Saint-Germain": ("psg", "Paris SG", "PSG"), "RC Lens": ("lens", "Lens", "RCL"),
            "RC Strasbourg Alsace": ("strasbourg", "Strasbourg", "STR"), "Stade Brestois 29": ("brest", "Brest", "SB29"),
            "Stade Rennais": ("rennes", "Rennes", "REN"), "Stade Rennais FC": ("rennes", "Rennes", "REN"),
            "Toulouse FC": ("toulouse", "Toulouse", "TFC"),
        },
    },
}

# Premier League team names as open-matchday spells them -> FPL-pipeline team_key,
# used only to add goal timing and corners by half to the Premier League profiles.
EPL_OM = "ENG_1_premier-league"
