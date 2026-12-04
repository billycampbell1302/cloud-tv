"""
Live channel tidy-up: Sky-style numbering, one entry per channel, junk removed.

Provider lists are messy: "UK: BBC ONE ᴴᴰ", "BBC One FHD", "BBC One SD",
"BBC One (Backup)", "BBC One London HD"... This module:

  * reads each name into  base channel + quality + region + backup flag
  * merges every version of a channel into ONE entry, keeping the versions as
    switchable sources (best first)
  * gives it its Sky UK number and section (Sky line-up, reviewed June 2026)
  * drops shopping, religion, gambling, pay-per-view placeholders, 24/7 loops,
    radio, and overseas English-language channels (configurable)
"""
import re

# --------------------------------------------------------------------------- #
# Sky UK EPG (rxtvinfo.com, reviewed 26 Jun 2026) + older/alternative names
# (num, display name, aliases)
# --------------------------------------------------------------------------- #
SKY = [
    (101, "BBC One", ["bbc one", "bbc 1", "bbc1"]),
    (102, "BBC Two", ["bbc two", "bbc 2", "bbc2"]),
    (103, "ITV1", ["itv1", "itv 1", "itv", "itv one"]),
    (104, "Channel 4", ["channel 4", "channel four", "c4", "ch4"]),
    (105, "Channel 5", ["channel 5", "5", "five", "channel five", "ch5"]),
    (106, "Sky One", ["sky one", "sky 1", "sky1", "sky max", "sky showcase"]),
    (107, "Sky Witness", ["sky witness"]),
    (108, "Sky Atlantic", ["sky atlantic"]),
    (109, "U&Alibi", ["u and alibi", "alibi", "uandalibi"]),
    (110, "U&Gold", ["u and gold", "gold", "uk gold"]),
    (111, "U&Dave", ["u and dave", "dave"]),
    (112, "Comedy Central", ["comedy central"]),
    (113, "Sky Comedy", ["sky comedy"]),
    (114, "Sky Documentaries", ["sky documentaries", "sky docs"]),
    (115, "BBC Three", ["bbc three", "bbc 3", "bbc3"]),
    (116, "BBC Four", ["bbc four", "bbc 4", "bbc4"]),
    (117, "London TV", ["london tv"]),
    (118, "ITV2", ["itv2", "itv 2"]),
    (119, "ITV3", ["itv3", "itv 3"]),
    (120, "ITV4", ["itv4", "itv 4"]),
    (121, "Sky Crime", ["sky crime"]),
    (122, "Sky Arts", ["sky arts"]),
    (123, "Sky History", ["sky history", "history", "history channel"]),
    (124, "Sky Nature", ["sky nature"]),
    (125, "Discovery", ["discovery", "discovery channel"]),
    (126, "MTV", ["mtv"]),
    (127, "Comedy Central Extra", ["comedy central extra", "comedy central xtra"]),
    (128, "5Star", ["5star", "5 star", "five star"]),
    (129, "National Geographic", ["nat geo", "national geographic", "natgeo"]),
    (130, "Challenge", ["challenge"]),
    (131, "ITV Quiz", ["itv quiz"]),
    (132, "U&W", ["u and w", "w"]),
    (133, "TLC", ["tlc"]),
    (135, "E4", ["e4"]),
    (136, "More4", ["more4", "more 4"]),
    (137, "4seven", ["4seven", "4 seven"]),
    (138, "E4 Extra", ["e4 extra"]),
    (139, "Crime+Investigation", ["crime investigation", "crime and investigation", "crime+investigation"]),
    (140, "Quest", ["quest"]),
    (141, "5USA", ["5usa", "5 usa"]),
    (142, "Really", ["really"]),
    (143, "U&Drama", ["u and drama", "drama", "uktv drama"]),
    (144, "Food Network", ["food network"]),
    (145, "Sky Sci-Fi", ["sky sci fi", "sky scifi"]),
    (146, "True Crime", ["true crime"]),
    (147, "True Crime Xtra", ["true crime xtra", "true crime extra"]),
    (148, "Legend", ["legend"]),
    (149, "Quest Red", ["quest red"]),
    (150, "5Action", ["5action", "5 action"]),
    (151, "Sky Mix", ["sky mix"]),
    (153, "5Select", ["5select", "5 select"]),
    (154, "ID", ["id", "investigation discovery"]),
    (155, "U&Yesterday", ["u and yesterday", "yesterday"]),
    (156, "Blaze", ["blaze"]),
    (157, "Great! TV", ["great tv"]),
    (158, "Discovery Turbo", ["discovery turbo"]),
    (159, "DMAX", ["dmax"]),
    (161, "Discovery History", ["discovery history"]),
    (162, "Animal Planet", ["animal planet"]),
    (165, "Nat Geo Wild", ["nat geo wild", "national geographic wild"]),
    (166, "U&Eden", ["u and eden", "eden"]),
    (167, "Discovery Science", ["discovery science"]),
    (169, "BBC Alba", ["bbc alba"]),
    (170, "Together", ["together", "together tv"]),
    (171, "That's TV", ["thats tv"]),
    (173, "PBS America", ["pbs america"]),
    (176, "Court TV", ["court tv"]),
    (178, "Travelxp", ["travelxp", "travel xp"]),
    (180, "BBC Scotland", ["bbc scotland"]),
    (182, "Rewind TV", ["rewind tv"]),
    (203, "ITV1+1", ["itv1 +1", "itv +1", "itv 1 +1"]),
    (204, "Channel 4+1", ["channel 4 +1", "c4 +1"]),
    (205, "Channel 5+1", ["channel 5 +1", "5 +1"]),
    (207, "Sky Witness+1", ["sky witness +1"]),
    (208, "Sky Atlantic+1", ["sky atlantic +1"]),
    (209, "U&Alibi+1", ["alibi +1", "u and alibi +1"]),
    (210, "U&Gold+1", ["gold +1", "u and gold +1"]),
    (211, "U&Dave ja vu", ["dave ja vu", "u and dave ja vu"]),
    (212, "Comedy Central+1", ["comedy central +1"]),
    (218, "ITV2+1", ["itv2 +1", "itv 2 +1"]),
    (219, "ITV3+1", ["itv3 +1", "itv 3 +1"]),
    (220, "ITV4+1", ["itv4 +1", "itv 4 +1"]),
    (221, "Sky Crime+1", ["sky crime +1"]),
    (225, "Discovery+1", ["discovery +1"]),
    (228, "5Star+1", ["5star +1"]),
    (229, "Nat Geo+1", ["nat geo +1"]),
    (232, "U&W+1", ["w +1", "u and w +1"]),
    (233, "TLC+1", ["tlc +1"]),
    (235, "E4+1", ["e4 +1"]),
    (236, "More4+1", ["more4 +1"]),
    (240, "Quest+1", ["quest +1"]),
    (241, "5USA+1", ["5usa +1"]),
    (242, "Really+1", ["really +1"]),
    (243, "U&Drama+1", ["drama +1", "u and drama +1"]),
    (255, "U&Yesterday+1", ["yesterday +1", "u and yesterday +1"]),
    (301, "Sky Cinema Premiere", ["sky cinema premiere", "sky premiere"]),
    (302, "Sky Cinema Select", ["sky cinema select"]),
    (303, "Sky Cinema Hits", ["sky cinema hits"]),
    (304, "Sky Cinema Family", ["sky cinema family"]),
    (305, "Disney+ Cinema", ["disney cinema", "disney+ cinema"]),
    (306, "Sky Cinema Action", ["sky cinema action"]),
    (307, "Sky Cinema Greats", ["sky cinema greats"]),
    (308, "Sky Cinema Comedy", ["sky cinema comedy"]),
    (309, "Sky Cinema Thriller", ["sky cinema thriller"]),
    (310, "Sky Cinema Drama", ["sky cinema drama"]),
    (311, "Sky Cinema Sci-Fi & Horror", ["sky cinema sci fi horror", "sky cinema scifi horror", "sky cinema sci fi and horror"]),
    (312, "Sky Cinema Animation", ["sky cinema animation"]),
    (313, "Film4", ["film4", "film 4"]),
    (314, "Film4+1", ["film4 +1"]),
    (315, "Movies 24", ["movies 24", "movies24"]),
    (316, "Legend Xtra", ["legend xtra", "legend extra"]),
    (318, "Great! Action", ["great action"]),
    (320, "Great! Mystery", ["great mystery"]),
    (322, "Great! Romance", ["great romance"]),
    (324, "Talking Pictures TV", ["talking pictures", "talking pictures tv", "talkingpictures"]),
    (354, "Clubland TV", ["clubland", "clubland tv"]),
    (355, "NOW 70s", ["now 70s"]),
    (356, "NOW 80s", ["now 80s"]),
    (357, "NOW 90s & 00s", ["now 90s", "now 90s 00s", "now 90s and 00s"]),
    (358, "NOW Rock", ["now rock"]),
    (401, "Sky Sports Main Event", ["sky sports main event"]),
    (402, "Sky Sports Premier League", ["sky sports premier league", "sky sports pl"]),
    (403, "Sky Sports Football", ["sky sports football"]),
    (404, "Sky Sports+", ["sky sports +", "sky sports plus"]),
    (405, "Sky Sports Cricket", ["sky sports cricket"]),
    (406, "Sky Sports Golf", ["sky sports golf"]),
    (407, "Sky Sports F1", ["sky sports f1", "sky sports formula 1"]),
    (408, "Sky Sports Tennis", ["sky sports tennis"]),
    (409, "Sky Sports News", ["sky sports news"]),
    (410, "TNT Sports 1", ["tnt sports 1"]),
    (411, "TNT Sports 2", ["tnt sports 2"]),
    (412, "Sky Sports Action", ["sky sports action"]),
    (413, "TNT Sports 3", ["tnt sports 3"]),
    (414, "TNT Sports 4", ["tnt sports 4"]),
    (415, "Sky Sports Racing", ["sky sports racing"]),
    (416, "Sky Sports Mix", ["sky sports mix"]),
    (418, "MUTV", ["mutv"]),
    (419, "Premier Sports 1", ["premier sports 1"]),
    (420, "Premier Sports 2", ["premier sports 2"]),
    (423, "LFCTV", ["lfctv", "lfc tv"]),
    (424, "Racing TV", ["racing tv"]),
    (501, "Sky News", ["sky news"]),
    (502, "Bloomberg", ["bloomberg", "bloomberg tv"]),
    (503, "BBC News", ["bbc news"]),
    (504, "BBC Parliament", ["bbc parliament"]),
    (505, "CNBC", ["cnbc"]),
    (506, "CNN", ["cnn", "cnn international"]),
    (508, "Euronews", ["euronews"]),
    (510, "France 24", ["france 24"]),
    (511, "Al Jazeera English", ["al jazeera english", "al jazeera"]),
    (512, "GB News", ["gb news"]),
    (601, "Cartoon Network", ["cartoon network"]),
    (603, "Boomerang", ["boomerang"]),
    (604, "Nickelodeon", ["nickelodeon", "nick"]),
    (605, "Nicktoons", ["nicktoons"]),
    (606, "Nick Jr.", ["nick jr", "nick junior"]),
    (607, "CBBC", ["cbbc"]),
    (608, "CBeebies", ["cbeebies"]),
    (609, "Sky Kids", ["sky kids"]),
    (610, "Cartoonito", ["cartoonito"]),
    (612, "Nick Jr. Too", ["nick jr too", "nick junior too"]),
    (613, "Disney Junior", ["disney jr", "disney junior"]),
    (623, "Baby TV", ["baby tv", "babytv"]),
]

SECTION = [(101, 299, "Entertainment"), (300, 349, "Movies"), (350, 399, "Music"),
           (400, 499, "Sports"), (500, 579, "News"), (600, 659, "Kids")]
HIDDEN_RANGES = [(490, 499), (580, 599), (660, 699)]  # box office, religion, shopping
DOCS = re.compile(r"discovery|nat ?geo|national geographic|history|documentar|animal planet|science|pbs|nature|quest|really|dmax|blaze|crime|true crime|\bid\b", re.I)

# --------------------------------------------------------------------------- #
SUPERSCRIPT = str.maketrans({
    "ᴬ": "A", "ᴮ": "B", "ᴰ": "D", "ᴱ": "E", "ᴳ": "G", "ᴴ": "H", "ᴵ": "I", "ᴶ": "J", "ᴷ": "K",
    "ᴸ": "L", "ᴹ": "M", "ᴺ": "N", "ᴼ": "O", "ᴾ": "P", "ᴿ": "R", "ᵀ": "T", "ᵁ": "U", "ⱽ": "V",
    "ᵂ": "W", "ᶠ": "F", "ᵖ": "P", "ˢ": "S", "ᵛ": "V", "ⁱ": "I", "ⁿ": "N", "ʰ": "H", "ᵈ": "D",
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+",
})
_SUP_CHARS = "ᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂᶠᵖˢᵛⁱⁿʰᵈ⁰¹²³⁴⁵⁶⁷⁸⁹⁺"
SUPER_RUN = re.compile("[" + _SUP_CHARS + "]+")

PREFIX = re.compile(r"^\s*(?:\[[^\]]{1,14}\]|\((?:uk|gb|en|eng|ie)\)|(?:uk|gb|en|eng|ie|irl|united kingdom|england)\s*(?:[|:»\-–]+|\s(?=\S)))\s*", re.I)
Q_UHD = re.compile(r"\b(4k|uhd|2160p?)\b", re.I)
Q_FHD = re.compile(r"\b(fhd|1080[pi]?|full\s*hd)\b", re.I)
Q_HD = re.compile(r"\b(hd|720p?)\b", re.I)
Q_SD = re.compile(r"\b(sd|576[pi]?|480p?|lq)\b", re.I)
HEVC = re.compile(r"\b(hevc|h\.?265|x265)\b", re.I)
BACKUP = re.compile(r"\b(back\s*up|bk|b/u|alt(?:ernative)?|server\s*\d+|srv\s*\d+|source\s*\d+|mirror|2nd|second)\b|\(\s*\d\s*\)\s*$|#\s*\d+\s*$", re.I)
NOISE = re.compile(r"\b(\d{2,3}\s?fps|raw|vip|multi|dd\s*5\.1|5\.1|dolby|uk only|geo|direct|nobuffer|no buffer|premium|plus\b(?!\s*1))", re.I)
PLUS1 = re.compile(r"(\+\s*1|\bplus\s*1)\b", re.I)
# provider spellings (normalised) -> canonical region
REGION_ALIASES = {
    "london": "london", "east": "east", "anglia": "anglia", "anglia east": "anglia", "anglia west": "anglia",
    "east midlands": "east midlands", "east mids": "east midlands", "e mids": "east midlands", "em": "east midlands",
    "west midlands": "west midlands", "west mids": "west midlands", "w mids": "west midlands", "wm": "west midlands",
    "midlands": "west midlands", "central": "west midlands",
    "north west": "north west", "n west": "north west", "nw": "north west", "granada": "north west",
    "north east": "north east", "n east": "north east", "ne": "north east", "tyne tees": "north east",
    "ne and cumbria": "north east", "north east and cumbria": "north east", "cumbria": "cumbria", "border": "border",
    "south east": "south east", "s east": "south east", "se": "south east", "meridian": "south east",
    "south west": "south west", "s west": "south west", "sw": "south west", "westcountry": "south west",
    "south": "south", "west": "west", "north": "north",
    "yorkshire": "yorkshire", "yorks": "yorkshire", "yorks and lincs": "yorkshire", "calendar": "yorkshire",
    "channel islands": "channel islands", "ci": "channel islands", "scotland": "scotland", "wales": "wales",
    "cymru": "wales", "northern ireland": "northern ireland", "ni": "northern ireland", "oxford": "oxford",
    "cambridge": "east", "humberside": "yorkshire", "lincolnshire": "yorkshire",
}
REGION_NAMES = {"east midlands": "East Midlands", "west midlands": "West Midlands", "north west": "North West",
                "north east": "North East", "south east": "South East", "south west": "South West",
                "channel islands": "Channel Islands", "northern ireland": "Northern Ireland"}
REGION_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, REGION_ALIASES), key=len, reverse=True)) + r")\b")
REGIONAL_FAMILIES = re.compile(r"^(bbc one|bbc two|bbc 1|bbc 2|bbc1|bbc2|itv1|itv 1|itv|stv)\b")

JUNK = re.compile(
    r"24\s*/\s*7|\b24-7\b|\b247\b|\bppv\b|pay\s*per\s*view|box\s*office|\bevents?\s*\d+|\bevents?\s+only"
    r"|\breplay\b|\bradio\b|\bvod\b|\btest\b|\binfo\b|no\s*signal|\bshop(ping)?\b|qvc|ideal world|gemporia"
    r"|jewell?ery|\btjc\b|tv warehouse|high street tv|best direct|hobby\s*maker|cruise\s*1st|must\s*have\s*ideas"
    r"|\bbingo\b|casino|poker|\bdating\b|god channel|revelation|\btbn\b|daystar|loveworld|ewtn|\bfaith\b"
    r"|gospel|dunamis|sonlife|word network|church|peace tv|\bislam|quran|\bmatch\s*\d+\b|\bgame\s*\d+\b"
    r"|\bcam\s*\d+\b|fan\s*zone|multi\s*screen|\badult|\bxxx\b|babestation|\bsex",
    re.I)
OVERSEAS = re.compile(r"^\s*(?:us|usa|ca|can|au|aus|nz|za|in|ind|ph|ng|jm|tt|latino|mx)\s*[|:\-]"
                      r"|\b(usa|united states|canada|australia|new zealand|south africa|india|nigeria|caribbean)\b", re.I)


def norm(s):
    s = s.lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"\+\s*1\b", " +1 ", s)
    s = re.sub(r"[^a-z0-9+]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


INDEX = {}
for num, disp, aliases in SKY:
    for a in aliases + [disp]:
        INDEX.setdefault(norm(a), (num, disp))


def parse(name):
    """'UK: BBC ONE ᴴᴰ London (Backup)' -> base='bbc one', q='hd', region='london', backup=True"""
    s = SUPER_RUN.sub(lambda m: " " + m.group(0).translate(SUPERSCRIPT) + " ", name or "")
    for _ in range(3):
        s2 = PREFIX.sub("", s)
        if s2 == s:
            break
        s = s2
    q = "uhd" if Q_UHD.search(s) else "fhd" if Q_FHD.search(s) else "hd" if Q_HD.search(s) else "sd" if Q_SD.search(s) else ""
    hevc = bool(HEVC.search(s))
    backup = bool(BACKUP.search(s))
    for rx in (Q_UHD, Q_FHD, Q_HD, Q_SD, HEVC, BACKUP, NOISE):
        s = rx.sub(" ", s)
    s = re.sub(r"[\[\](){}|]+", " ", s)
    s = PLUS1.sub(" +1 ", s)
    display = re.sub(r"\s+", " ", s).strip(" -–:|")
    base = norm(display)
    region = ""
    if REGIONAL_FAMILIES.match(base):
        m = REGION_RE.search(base)
        if m:
            region = REGION_ALIASES[m.group(1)]
            base = norm(REGION_RE.sub(" ", base))
    return {"base": base, "display": display, "q": q, "hevc": hevc, "backup": backup, "region": region}


def sky_lookup(base):
    hit = INDEX.get(base)
    if not hit and base.startswith("the "):
        hit = INDEX.get(base[4:])
    if not hit:
        hit = INDEX.get(re.sub(r"\s+(uk|tv|channel)$", "", base))
    return hit


def section_of(num):
    for lo, hi, name in SECTION:
        if lo <= num <= hi:
            return name
    return "Entertainment"


def genre_from_cat(cat, name=""):
    c = f"{cat} {name}".lower()
    if re.search(r"kids|child|cartoon|disney|junior|\bfamily\b|nick|cbeebies|cbbc|boomerang", c): return "Kids"
    if re.search(r"sport|espn|tnt sport|football|racing|ufc|wwe|boxing|\bf1\b|golf|cricket|rugby|premier", c): return "Sports"
    if re.search(r"movie|cinema|\bfilm", c): return "Movies"
    if re.search(r"news|cnbc|bloomberg", c): return "News"
    if re.search(r"document|docu|history|discovery|nat geo|geographic|science", c): return "Documentaries"
    if re.search(r"music|mtv|vevo|\bhits\b|kerrang|\bkiss\b|magic", c): return "Music"
    return "Entertainment"


def nice_name(display):
    words = display.split()
    if display.isupper() or display.islower():
        out = []
        for w in words:
            if len(w) <= 3 and w.isalpha() and w.upper() in {"BBC", "ITV", "TV", "UK", "MTV", "CNN", "TLC", "ID", "E4", "S4C", "STV", "CBS", "NBC", "ABC", "HGTV", "AMC"}:
                out.append(w.upper())
            else:
                out.append(w[:1].upper() + w[1:].lower())
        return " ".join(out)
    return display


SEC_ORDER = ["Entertainment", "Movies", "Music", "Sports", "News", "Kids", "Documentaries"]
Q_RANK = {"fhd": 0, "hd": 1, "uhd": 2, "": 3, "sd": 5}
Q_LABEL = {"uhd": "4K", "fhd": "Full HD", "hd": "HD", "sd": "SD", "": "Standard"}


def build(streams, cats, keep, regions=("east", "anglia", "london"), uk_only=True):
    """streams: raw get_live_streams; cats: {id: name}; keep(name, cat)->bool"""
    fams = {}
    for s in streams:
        raw = (s.get("name") or "").strip()
        cat = cats.get(str(s.get("category_id")), "")
        if not raw or JUNK.search(raw) or JUNK.search(cat) or not keep(raw, cat):
            continue
        if uk_only and (OVERSEAS.search(cat) or OVERSEAS.search(raw)):
            continue
        p = parse(raw)
        if len(p["base"]) < 1:
            continue
        hit = sky_lookup(p["base"])
        if hit and any(lo <= hit[0] <= hi for lo, hi in HIDDEN_RANGES):
            continue
        key = f"sky{hit[0]}" if hit else p["base"]
        f = fams.setdefault(key, {"hit": hit, "variants": [], "p": p, "cat": cat})
        f["variants"].append((s, p, cat))

    out = []
    pref = [r.lower() for r in regions]
    for key, f in fams.items():
        def rank(v):
            s, p, _ = v
            reg = p["region"]
            r_reg = pref.index(reg) if reg in pref else (len(pref) if not reg else 20)
            return (p["backup"] * 100 + r_reg * 6 + Q_RANK.get(p["q"], 3) + (4 if p["hevc"] else 0), s.get("stream_id") or 0)
        vs = sorted(f["variants"], key=rank)[:10]
        regions_present = {p["region"] for _, p, _ in vs if p["region"]}
        labels, sources = {}, []
        for s, p, _ in vs:
            lab = Q_LABEL.get(p["q"], "Standard")
            if p["region"] and len(regions_present) > 1:
                lab += " " + REGION_NAMES.get(p["region"], p["region"].title())
            if p["hevc"]:
                lab += " HEVC"
            if p["backup"]:
                lab += " backup"
            labels[lab] = labels.get(lab, 0) + 1
            if labels[lab] > 1:
                lab += f" {labels[lab]}"
            try:
                arch = int(s.get("tv_archive_duration") or 0) if str(s.get("tv_archive") or "0") == "1" else 0
            except (TypeError, ValueError):
                arch = 0
            sources.append({"id": s.get("stream_id"), "label": lab, "arch": arch})
        best_s, best_p, best_cat = vs[0]
        hit = f["hit"]
        if hit:
            num, name = hit
            sec = section_of(num)
            g = "Documentaries" if sec == "Entertainment" and DOCS.search(name) else sec
        else:
            num, name = None, nice_name(best_p["display"])
            g = genre_from_cat(best_cat, name)
            sec = g
        logo = next((s.get("stream_icon") for s, _, _ in vs if s.get("stream_icon")), "")
        archived = [x for x in sources if x["arch"]]
        out.append({"id": best_s.get("stream_id"), "key": key, "name": name, "num": num,
                    "logo": logo, "cat": best_cat, "g": g, "sec": sec, "sources": sources,
                    "arch": max((x["arch"] for x in archived), default=0),
                    "archId": archived[0]["id"] if archived else None})

    out.sort(key=lambda c: (0, c["num"], c["name"].lower()) if c["num"] else
             (1, SEC_ORDER.index(c["sec"]) if c["sec"] in SEC_ORDER else 99, c["name"].lower()))
    return out
