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
}
LEVER = {
    "foodstuffs": "Foodstuffs", "cin7": "Cin7",
    "mable": "Mable", "immutable": "Immutable", "deputy": "Deputy",
    "meesho": "Meesho", "zeta": "Zeta",
}
ASHBY = {
    "halter": "Halter", "zuru": "ZURU", "xero": "Xero", "auror": "Auror", "tracksuit": "Tracksuit", "caruso": "Caruso",
    "airwallex": "Airwallex", "neara": "Neara", "lorikeet": "Lorikeet", "workyard": "Workyard",
    "siteminder": "SiteMinder", "lightspeedhq": "Lightspeed",
    "notion": "Notion", "getyourguide": "GetYourGuide", "mollie": "Mollie",
}
SMARTRECRUITERS = {
    "AirNewZealand": "Air New Zealand", "OceanaGold": "OceanaGold", "contactenergy": "Contact Energy",
    "genesis": "Genesis Energy", "Wetaworkshop": "Wētā Workshop", "wetadigital": "Wētā FX", "a44games": "A44 Games",
    "partly": "Partly",
    "canva": "Canva", "judobank": "Judo Bank", "seek": "SEEK", "carsales": "carsales", "xplor": "Xplor",
}
WORKABLE = {"dawnaerospace": "Dawn Aerospace", "rokt": "Rokt"}
