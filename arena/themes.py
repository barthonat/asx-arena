"""Plain-English explainers for the big themes behind market headlines.

Each theme says what the event can do to the world, how that reaches the
Australian share market, who tends to gain or lose on the ASX, and what to
watch next. Headlines are matched to themes by keywords, most specific first.
These are general patterns, not predictions: markets often react differently.
"""
import json
import re

THEMES = [
    {
        "id": "red_sea", "title": "Red Sea shipping and Houthi attacks",
        "keys": ["red sea", "houthi", "suez", "bab el-mandeb", "bab al-mandab", "yanbu"],
        "world": "About an eighth of world trade normally sails through the Red Sea and the Suez Canal, the "
                 "short route between Asia and Europe. Since late 2023, Houthi attacks have pushed many ships "
                 "the long way round Africa, adding one to two weeks and raising freight and insurance costs. "
                 "Saudi Arabia's Red Sea ports matter for oil too: Saudi Arabia pipes crude across the country "
                 "to Yanbu so it can export without passing through the Strait of Hormuz. A threat to those "
                 "ports threatens that back-up route.",
        "chain": ["Attacks or threats on shipping or ports",
                  "Fewer or slower deliveries of oil and goods; dearer shipping insurance",
                  "Oil and freight prices tend to rise",
                  "Petrol and imported goods get dearer, which feeds inflation",
                  "Higher inflation makes interest-rate cuts less likely"],
        "winners": "Oil and gas producers (Woodside, Santos) if oil rises; gold miners (Northern Star, "
                   "Evolution) if investors seek safety.",
        "losers": "Airlines (Qantas) and transport firms facing dearer fuel; retailers that import goods; "
                  "rate-sensitive shares (property, tech) if inflation fears grow.",
        "watch": "The oil price (Brent), shipping costs, and whether threats turn into actual attacks.",
    },
    {
        "id": "hormuz", "title": "The Strait of Hormuz",
        "keys": ["hormuz"],
        "world": "Roughly a fifth of the world's oil, and a large share of its liquefied gas, passes through "
                 "this narrow strait between Iran and Oman. Any threat to close it raises fears of a sudden "
                 "supply shortage.",
        "chain": ["Threat to the strait", "Traders price in a possible shortage", "Oil and gas prices jump",
                  "Fuel and energy bills rise worldwide", "Inflation and slower growth fears"],
        "winners": "Oil and gas producers (Woodside, Santos); gold miners.",
        "losers": "Airlines, transport and energy-hungry manufacturers; the wider market if fear spreads.",
        "watch": "Oil prices, tanker traffic reports, and any talks that ease tension.",
    },
    {
        "id": "opec", "title": "OPEC+ and oil supply",
        "keys": ["opec"],
        "world": "OPEC+ is a group of oil exporters led by Saudi Arabia and Russia that sets production "
                 "targets. Cutting output tends to lift prices; raising output, or members leaving the group "
                 "and pumping more, tends to lower them.",
        "chain": ["OPEC+ changes output plans", "World oil supply expected to shrink or grow",
                  "Oil price moves the opposite way to supply", "Fuel costs and inflation follow"],
        "winners": "Oil producers when supply is cut; airlines and transport when supply grows.",
        "losers": "The reverse: producers when more oil is coming; fuel users when supply is cut.",
        "watch": "The next OPEC+ meeting and whether members stick to their quotas.",
    },
    {
        "id": "middle_east", "title": "Middle East conflict",
        "keys": ["iran", "israel", "gaza", "lebanon", "hezbollah", "saudi", "iraq", "yemen", "syria"],
        "world": "The Middle East produces about a third of the world's oil. Conflict there matters to markets "
                 "mostly through the risk to oil and gas supply and to shipping routes, and through general "
                 "nervousness that makes investors cautious.",
        "chain": ["Conflict or escalation", "Fear of disrupted oil supply or shipping",
                  "Oil and gold often rise; shares may dip as investors get cautious",
                  "If it calms down, those moves often reverse"],
        "winners": "Energy producers, gold miners, defence suppliers.",
        "losers": "Airlines and travel; the broader market in a sharp escalation.",
        "watch": "Whether oil facilities or shipping lanes are directly affected, and ceasefire talks.",
    },
    {
        "id": "rba", "title": "Interest rates in Australia (the RBA)",
        "keys": ["rba", "reserve bank", "cash rate", "rate cut", "rate hike", "rate rise", "interest rate", "bullock"],
        "world": "The Reserve Bank of Australia sets the cash rate, which drives mortgage, business-loan and "
                 "savings rates. It raises rates to cool inflation and cuts them to support growth.",
        "chain": ["RBA raises or cuts (or hints that it will)", "Borrowing costs change across the economy",
                  "Spending, house prices and company profits respond over months",
                  "Share prices react straight away to the expected path"],
        "winners": "From cuts: property trusts, builders, retailers and growth/tech shares. From hikes: banks' "
                   "lending margins can improve, and savers earn more.",
        "losers": "From hikes: property, retailers and heavily indebted companies. From cuts: savers.",
        "watch": "The next RBA meeting, its statement wording, and the inflation (CPI) figures that drive it.",
    },
    {
        "id": "inflation", "title": "Inflation (CPI)",
        "keys": ["cpi", "inflation", "consumer price"],
        "world": "Inflation is how fast prices are rising. When it runs above target (2–3% a year in "
                 "Australia), central banks tend to keep rates high or raise them; when it cools, they can cut.",
        "chain": ["Inflation figure comes out hotter or cooler than expected",
                  "Markets change their bets on future interest rates",
                  "Bond yields move", "Shares re-price, especially rate-sensitive ones"],
        "winners": "A cooler-than-expected figure helps property, tech and retailers.",
        "losers": "A hotter-than-expected figure hurts the same groups.",
        "watch": "Whether the figure beat or missed forecasts, not just its size. US inflation matters "
                 "too, because it moves the US Federal Reserve and world markets.",
    },
    {
        "id": "fed", "title": "US interest rates (the Federal Reserve)",
        "keys": ["fed ", "federal reserve", "powell", "fomc", "treasury yield", "10-year yield", "fed hike", "fed cut"],
        "world": "US interest rates set the tone for money worldwide. Higher US rates strengthen the US "
                 "dollar and make shares everywhere look less attractive compared with safe bonds.",
        "chain": ["Fed signals higher or lower rates", "US bond yields and the US dollar move",
                  "The Australian dollar and global shares react", "The ASX usually follows Wall Street the next morning"],
        "winners": "Lower US rates: global growth and tech shares, gold.",
        "losers": "Higher US rates: tech and property shares, and the Australian dollar.",
        "watch": "Fed meetings, US inflation and jobs data, and the US 10-year yield.",
    },
    {
        "id": "tariffs", "title": "Tariffs and trade wars",
        "keys": ["tariff", "trade war", "trade deal", "trade status", "export ban", "import ban", "sanction"],
        "world": "A tariff is a tax on imported goods. It makes trade dearer, can push up prices and slow "
                 "growth, and invites retaliation. Trade deals do the opposite.",
        "chain": ["New or higher tariffs announced", "Imported goods get dearer; exporters lose sales",
                  "Slower global growth and higher inflation are feared", "Shares in trade-exposed companies fall"],
        "winners": "Local producers shielded from imports; a trade deal or truce lifts the whole market.",
        "losers": "Exporters and companies with global supply chains; Australian miners if China's "
                  "economy is hit, because China buys much of what Australia digs up.",
        "watch": "Who the tariffs target, whether they actually start, and any retaliation.",
    },
    {
        "id": "china", "title": "China's economy",
        "keys": ["china", "chinese", "beijing", "xi jinping", "xi-", "trump-xi", "yuan"],
        "world": "China is Australia's biggest customer, buying most of its iron ore and a lot of its coal, "
                 "gas, lithium and food. A stronger Chinese economy, especially its building industry, means "
                 "more demand for those resources.",
        "chain": ["China news: growth data, stimulus, property troubles or trade tension",
                  "Expected demand for iron ore and other commodities changes",
                  "Commodity prices move", "Australian miners' shares and the Australian dollar follow"],
        "winners": "Stimulus or strong data: BHP, Rio Tinto, Fortescue and other miners.",
        "losers": "Weak data or trade tension: the same miners, and the Australian dollar.",
        "watch": "Iron ore prices, Chinese factory and property data, and government stimulus.",
    },
    {
        "id": "iron_ore", "title": "Iron ore",
        "keys": ["iron ore"],
        "world": "Iron ore is Australia's single biggest export, used to make steel, mostly in China.",
        "chain": ["Iron ore price moves", "Miners' profits change", "Their share prices follow",
                  "Big miners are a large slice of the ASX 200, so the whole index feels it"],
        "winners": "When it rises: BHP, Rio Tinto, Fortescue, Mineral Resources.",
        "losers": "When it falls: the same companies, and federal government revenue.",
        "watch": "Chinese steel production and property construction.",
    },
    {
        "id": "gold", "title": "Gold",
        "keys": ["gold"],
        "world": "Investors buy gold as a safe haven in uncertain times and when interest rates are expected "
                 "to fall. A strong US dollar tends to weigh on it.",
        "chain": ["Fear or falling rates", "Demand for gold rises", "Gold price up", "Gold miners' profits and shares up"],
        "winners": "When gold rises: Northern Star, Evolution, Newmont and other gold miners.",
        "losers": "When gold falls: the same miners.",
        "watch": "US interest rates, the US dollar, and geopolitical tension.",
    },
    {
        "id": "oil", "title": "Oil prices",
        "keys": ["oil", "crude", "brent", "petrol", "fuel"],
        "world": "Oil prices are set by supply (OPEC+, US shale, conflicts) and demand (the world economy, "
                 "especially China and the US). They feed straight into petrol, transport and airline costs.",
        "chain": ["Oil supply or demand changes", "Oil price moves", "Energy companies' profits follow",
                  "Fuel costs ripple into inflation and consumer spending"],
        "winners": "Higher oil: Woodside, Santos and other producers.",
        "losers": "Higher oil: Qantas, transport and logistics firms, and consumers' spending power.",
        "watch": "Brent crude, OPEC+ decisions, and Middle East and Russia news.",
    },
    {
        "id": "jobs", "title": "Jobs and unemployment",
        "keys": ["unemployment", "jobless", "jobs", "labour force", "payrolls", "employment"],
        "world": "Jobs data shows how strong the economy is. Strong hiring supports spending but can keep "
                 "inflation and interest rates higher; rising unemployment does the opposite.",
        "chain": ["Jobs figure surprises", "Markets change their bets on rate moves",
                  "Bond yields and the currency move", "Shares re-price"],
        "winners": "Rising unemployment can make rate cuts likelier, which helps property and growth shares.",
        "losers": "The same rising unemployment hurts retailers and banks if it means a slowing economy.",
        "watch": "Whether the figure beat or missed forecasts, and what the RBA says next.",
    },
    {
        "id": "housing", "title": "House prices",
        "keys": ["house price", "housing", "property price", "home loan", "mortgage"],
        "world": "Housing is most Australians' biggest asset and the banks' biggest loan book. House prices "
                 "move with interest rates, migration and supply.",
        "chain": ["House prices rise or fall", "Household wealth and confidence follow",
                  "Spending and borrowing change", "Banks, builders and retailers feel it"],
        "winners": "Rising prices: banks (CBA, Westpac, NAB, ANZ), builders, real-estate firms (REA Group).",
        "losers": "Falling prices: the same groups.",
        "watch": "Interest rates, monthly price indexes, and new lending figures.",
    },
    {
        "id": "wall_street", "title": "Wall Street and global shares",
        "keys": ["wall street", "s&p 500", "nasdaq", "dow jones", "dow ", "santa rally", "stocks rally", "stock market"],
        "world": "US shares are more than half of the world's share market. Big moves overnight in New York "
                 "usually set the tone for the ASX the next morning.",
        "chain": ["US shares rise or fall overnight", "ASX futures move before the open",
                  "The ASX tends to open in the same direction, especially tech and miners"],
        "winners": "A strong night: most ASX sectors, especially tech (WiseTech, Xero) and miners.",
        "losers": "A weak night: the same, while defensive shares (supermarkets, utilities) hold up better.",
        "watch": "The S&P 500 and Nasdaq close, and ASX 200 futures before 10am.",
    },
    {
        "id": "aud", "title": "The Australian dollar",
        "keys": ["australian dollar", "aussie dollar", "aud/usd", "audusd"],
        "world": "The Australian dollar tends to rise when commodity prices and global confidence are strong, "
                 "and fall in fearful times.",
        "chain": ["The Australian dollar moves", "Overseas earnings change value in Australian dollars",
                  "Exporters and companies earning in US dollars gain or lose"],
        "winners": "A weaker dollar helps exporters and firms earning overseas (CSL, ResMed, Aristocrat, miners).",
        "losers": "A weaker dollar hurts importers and travel, because overseas goods and trips cost more.",
        "watch": "Commodity prices, the gap between Australian and US interest rates.",
    },
    {
        "id": "war", "title": "War and geopolitical risk",
        "keys": ["war ", "missile", "strike", "attack", "invasion", "ukraine", "russia", "troops", "military", "drone"],
        "world": "Conflicts unsettle markets through uncertainty, and sometimes directly through energy, "
                 "food or shipping supplies.",
        "chain": ["Conflict news", "Investors move from shares to safe havens (gold, bonds, US dollar)",
                  "Energy prices may jump if supply is at risk", "Markets often recover once the risk is clearer"],
        "winners": "Gold miners, energy producers, defence suppliers.",
        "losers": "Travel and airlines; the broader market in the short term.",
        "watch": "Whether the conflict affects energy, shipping or major economies, or stays local.",
    },
]
_BY_ID = {t["id"]: t for t in THEMES}


def match(title: str, limit=2):
    """Ids of the themes a headline touches, most specific first."""
    t = title.lower()
    out = []
    for th in THEMES:
        if any(re.search(r"(?<![a-z])" + re.escape(k.strip(" -")) + r"(?![a-z])", t) for k in th["keys"]):
            out.append(th["id"])
        if len(out) >= limit:
            break
    return out


def write(site_data_dir):
    """Save the theme library for the dashboard."""
    p = site_data_dir / "themes.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({t["id"]: {k: v for k, v in t.items() if k != "keys"} for t in THEMES}))
