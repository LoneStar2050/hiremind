"""Companies whose public job boards we read. To add one, open its careers page and look at where the job links go:

    boards.greenhouse.io/<id>  jobs.lever.co/<id>  jobs.ashbyhq.com/<id>
    jobs.smartrecruiters.com/<id>  apply.workable.com/<id>

Check that the board really belongs to the company you mean: short ids are often taken by someone else.
Only jobs in the regions in regions.py are kept. New Zealand employers come first.
"""

GREENHOUSE = {
    "rocketlab": "Rocket Lab", "released": "Re-Leased", "pushpay": "Pushpay", "octopusdeploy": "Octopus Deploy",
    # Australia
    "eucalyptus": "Eucalyptus", "block": "Block", "prospa": "Prospa", "buildkite": "Buildkite",
    "cultureamp": "Culture Amp", "nearmap": "Nearmap",
    # India
    "groww": "Groww", "inmobi": "InMobi", "druva": "Druva",
    "razorpaysoftwareprivatelimited": "Razorpay",
    # Several of our regions
    "stripe": "Stripe", "databricks": "Databricks", "hellofresh": "HelloFresh", "mongodb": "MongoDB", "okta": "Okta",
    "rubrik": "Rubrik", "gitlab": "GitLab", "datadog": "Datadog", "elastic": "Elastic", "twilio": "Twilio",
    "celonis": "Celonis", "adyen": "Adyen", "figma": "Figma",
    # Europe
    "monzo": "Monzo", "gocardless": "GoCardless", "n26": "N26", "contentful": "Contentful", "trivago": "trivago",
    "deliveroo": "Deliveroo",
    # With internships or graduate programmes
    "sigmoid": "Sigmoid", "highradius": "HighRadius", "glance": "Glance", "hackerrank": "HackerRank",
    "zscaler": "Zscaler", "towerresearchcapital": "Tower Research Capital", "alphagrepsecurities": "AlphaGrep",
    "gravitonresearchcapital": "Graviton Research Capital", "worldquant": "WorldQuant", "aqr": "AQR",
    "janestreet": "Jane Street", "davinciderivatives": "Da Vinci", "dropbox": "Dropbox", "imc": "IMC",
    "quberesearchandtechnologies": "Qube Research & Technologies", "jumptrading": "Jump Trading", "drweng": "DRW",
    "squarepointcapital": "Squarepoint Capital", "fiveringsllc": "Five Rings", "mangroup": "Man Group",
    "point72": "Point72", "schonfeld": "Schonfeld", "virtu": "Virtu Financial", "flowtraders": "Flow Traders",
    "flix": "Flix", "isaraerospace": "Isar Aerospace", "airbnb": "Airbnb", "pinterest": "Pinterest",
    "catawiki": "Catawiki", "planetlabs": "Planet", "mirakl": "Mirakl", "graphcore": "Graphcore",
    "helsing": "Helsing", "wolt": "Wolt", "bitpanda": "Bitpanda", "sentinellabs": "SentinelOne", "neo4j": "Neo4j",
    "scaleai": "Scale AI", "asana": "Asana", "dataiku": "Dataiku", "epicgames": "Epic Games", "raisin": "Raisin",
    "immoscout24": "ImmoScout24", "datacamp": "DataCamp", "auto1group": "AUTO1 Group",
}
LEVER = {
    "foodstuffs": "Foodstuffs", "cin7": "Cin7",
    "mable": "Mable", "immutable": "Immutable", "deputy": "Deputy",
    "meesho": "Meesho", "zeta": "Zeta", "paytm": "Paytm", "hevodata": "Hevo Data",
    "palantir": "Palantir",
}
ASHBY = {
    "halter": "Halter", "zuru": "ZURU", "xero": "Xero", "auror": "Auror", "tracksuit": "Tracksuit", "caruso": "Caruso",
    "airwallex": "Airwallex", "neara": "Neara", "lorikeet": "Lorikeet", "workyard": "Workyard",
    "siteminder": "SiteMinder", "lightspeedhq": "Lightspeed",
    "notion": "Notion", "getyourguide": "GetYourGuide", "mollie": "Mollie",
    "sarvam": "Sarvam AI", "tekion": "Tekion", "signoz": "SigNoz", "oaknorth": "OakNorth",
    "doctolib": "Doctolib", "snowflake": "Snowflake", "backmarket": "Back Market", "qonto": "Qonto", "alan": "Alan",
    "perplexity": "Perplexity", "wayve": "Wayve", "ledger": "Ledger", "clickhouse": "ClickHouse", "bounce": "Bounce",
    "parloa": "Parloa", "moss": "Moss", "enpal": "Enpal",
}
SMARTRECRUITERS = {
    "AirNewZealand": "Air New Zealand", "OceanaGold": "OceanaGold", "contactenergy": "Contact Energy",
    "genesis": "Genesis Energy", "Wetaworkshop": "Wētā Workshop", "wetadigital": "Wētā FX", "a44games": "A44 Games",
    "partly": "Partly",
    "canva": "Canva", "judobank": "Judo Bank", "seek": "SEEK", "carsales": "carsales", "xplor": "Xplor",
    "SWIGGY": "Swiggy", "ixigo": "ixigo", "ScalableGmbH": "Scalable Capital", "Wise": "Wise",
    "BoschGroup": "Bosch", "Continental": "Continental", "SIXT": "SIXT", "DeliveryHero": "Delivery Hero",
    "NielsenIQ": "NielsenIQ", "Devoteam": "Devoteam",
}
WORKABLE = {"dawnaerospace": "Dawn Aerospace", "rokt": "Rokt"}

# Big boards: keep only their internships, or they would bury everyone else (and SmartRecruiters needs a request per job)
INTERNSHIPS_ONLY = {"auto1group", "wolt", "enpal", "Wise", "BoschGroup", "Continental", "SIXT", "DeliveryHero", "NielsenIQ",
                    "Devoteam"}
