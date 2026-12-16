"""NBA teams: ESPN abbreviation -> standard three-letter key, name, short label, conference, aliases.

The key is the usual NBA abbreviation (GSW, NYK...), not ESPN's (GS, NY, UTAH...).
Aliases help map bookmaker names (pipe-separated in data/processed/teams.csv).
"""

TEAMS = {
    # espn: (key, name, short, conference, aliases)
    "ATL": ("ATL", "Atlanta Hawks", "Hawks", "East", ["Atlanta", "Hawks"]),
    "BOS": ("BOS", "Boston Celtics", "Celtics", "East", ["Boston", "Celtics"]),
    "BKN": ("BKN", "Brooklyn Nets", "Nets", "East", ["Brooklyn", "Nets"]),
    "CHA": ("CHA", "Charlotte Hornets", "Hornets", "East", ["Charlotte", "Hornets"]),
    "CHI": ("CHI", "Chicago Bulls", "Bulls", "East", ["Chicago", "Bulls"]),
    "CLE": ("CLE", "Cleveland Cavaliers", "Cavaliers", "East", ["Cleveland", "Cavaliers", "Cavs"]),
    "DAL": ("DAL", "Dallas Mavericks", "Mavericks", "West", ["Dallas", "Mavericks", "Mavs"]),
    "DEN": ("DEN", "Denver Nuggets", "Nuggets", "West", ["Denver", "Nuggets"]),
    "DET": ("DET", "Detroit Pistons", "Pistons", "East", ["Detroit", "Pistons"]),
    "GS": ("GSW", "Golden State Warriors", "Warriors", "West", ["Golden State", "Warriors", "GS Warriors"]),
    "HOU": ("HOU", "Houston Rockets", "Rockets", "West", ["Houston", "Rockets"]),
    "IND": ("IND", "Indiana Pacers", "Pacers", "East", ["Indiana", "Pacers"]),
    "LAC": ("LAC", "LA Clippers", "Clippers", "West", ["Los Angeles Clippers", "LA Clippers", "Clippers"]),
    "LAL": ("LAL", "Los Angeles Lakers", "Lakers", "West", ["LA Lakers", "Lakers"]),
    "MEM": ("MEM", "Memphis Grizzlies", "Grizzlies", "West", ["Memphis", "Grizzlies"]),
    "MIA": ("MIA", "Miami Heat", "Heat", "East", ["Miami", "Heat"]),
    "MIL": ("MIL", "Milwaukee Bucks", "Bucks", "East", ["Milwaukee", "Bucks"]),
    "MIN": ("MIN", "Minnesota Timberwolves", "Timberwolves", "West", ["Minnesota", "Timberwolves", "Wolves"]),
    "NO": ("NOP", "New Orleans Pelicans", "Pelicans", "West", ["New Orleans", "Pelicans"]),
    "NY": ("NYK", "New York Knicks", "Knicks", "East", ["New York", "Knicks", "NY Knicks"]),
    "OKC": ("OKC", "Oklahoma City Thunder", "Thunder", "West", ["Oklahoma City", "Thunder", "OKC Thunder"]),
    "ORL": ("ORL", "Orlando Magic", "Magic", "East", ["Orlando", "Magic"]),
    "PHI": ("PHI", "Philadelphia 76ers", "76ers", "East", ["Philadelphia", "76ers", "Sixers"]),
    "PHX": ("PHX", "Phoenix Suns", "Suns", "West", ["Phoenix", "Suns"]),
    "POR": ("POR", "Portland Trail Blazers", "Blazers", "West", ["Portland", "Trail Blazers", "Blazers"]),
    "SAC": ("SAC", "Sacramento Kings", "Kings", "West", ["Sacramento", "Kings"]),
    "SA": ("SAS", "San Antonio Spurs", "Spurs", "West", ["San Antonio", "Spurs"]),
    "TOR": ("TOR", "Toronto Raptors", "Raptors", "East", ["Toronto", "Raptors"]),
    "UTAH": ("UTA", "Utah Jazz", "Jazz", "West", ["Utah", "Jazz"]),
    "WSH": ("WAS", "Washington Wizards", "Wizards", "East", ["Washington", "Wizards"]),
}
KEY = {espn: v[0] for espn, v in TEAMS.items()}
INFO = {v[0]: v[1:] for v in TEAMS.values()}
