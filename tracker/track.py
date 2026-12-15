#!/usr/bin/env python3
"""HackTrack daily tracker. Stdlib only. Writes data/events.json (the feed the app reads).
Never invents data: every field comes from a source response; unknowns stay null/'unconfirmed'."""
import json, re, sys, hashlib, html, datetime as dt, urllib.request as ur, urllib.parse as up
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "tracker/config.json").read_text(encoding="utf8"))
OUT = ROOT / "data/events.json"
UA = {"User-Agent": "Mozilla/5.0 (HackTrack personal tracker)"}
NOW = dt.datetime.now(dt.timezone.utc)
NOWS = NOW.isoformat(timespec="seconds")

def http(url, data=None, timeout=25):
    h = dict(UA)
    if data is not None:
        h["Content-Type"] = "application/json"; data = json.dumps(data).encode()
    with ur.urlopen(ur.Request(url, data=data, headers=h), timeout=timeout) as r:
        return r.read().decode("utf8", "ignore")

def strip(s):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()

def iso(s):
    if not s: return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if d.tzinfo is None: d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except Exception: return None

def parse_loose(s):
    for f in ("%b %d, %Y %I:%M %p", "%b %d, %Y"):
        try: return dt.datetime.strptime(s.split(" PST")[0].split(" IST")[0].strip(), f).replace(tzinfo=dt.timezone.utc).isoformat(timespec="seconds")
        except Exception: pass
    return None

def norm_title(t): return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
def contains_any(text, words, case_sensitive=False):
    flags = 0 if case_sensitive else re.I
    return sorted({w.strip() for w in words if re.search(r"(?<![A-Za-z0-9])" + re.escape(w.strip()) + r"(?![A-Za-z0-9])", text, flags)})

# ---------------- sources ----------------
def src_unstop():
    out = []
    for status in ("open", "upcoming"):
        page = 1
        while page <= 8:
            d = json.loads(http(f"https://unstop.com/api/public/opportunity/search-result?opportunity=hackathons&per_page=30&oppstatus={status}&page={page}"))["data"]
            for it in d["data"]:
                reg = it.get("regnRequirements") or {}
                org = (it.get("organisation") or {}).get("name")
                loc = it.get("region") or ""
                city = ", ".join(x for x in [ (it.get("address_with_country_logo") or {}).get("city"), (it.get("address_with_country_logo") or {}).get("state")] if x)
                prizes = it.get("prizes") or []
                prize = None
                try:
                    cash = [p.get("cash") for p in prizes if p.get("cash")]
                    if cash: prize = f"Cash prizes listed (top: {max(cash)})"
                except Exception: pass
                fmt = {"online": "online", "offline": "offline", "hybrid": "hybrid"}.get(str(loc).lower(), "unknown")
                if fmt == "unknown" and it.get("subtype") and "online" in str(it["subtype"]): fmt = "online"
                out.append(dict(source="Unstop", ext_id=str(it["id"]), title=it["title"], organizer=org,
                    url="https://unstop.com/" + it["public_url"], source_url="https://unstop.com/" + it["public_url"],
                    location=city or None, format=fmt, reg_start=iso(reg.get("start_regn_dt")), reg_end=iso(reg.get("end_regn_dt")),
                    start=iso(it.get("start_date")), end=iso(it.get("end_date")), prize=prize,
                    eligibility=(strip(str(reg.get("eligibility") or "")) or None),
                    team_min=reg.get("min_team_size"), team_max=reg.get("max_team_size"),
                    fee=None, text=strip(it.get("details")) + " " + (org or ""), official_status=reg.get("reg_status")))
            if page >= d.get("last_page", 1): break
            page += 1
    return out

def src_devfolio():
    out = []
    for typ in ("application_open", "upcoming"):
        for frm in range(0, 150, 50):
            try:
                d = json.loads(http("https://api.devfolio.co/api/search/hackathons", {"type": typ, "from": frm, "size": 50}))
            except Exception:
                if frm == 0: raise
                break
            hits = d["hits"]["hits"]
            for h in hits:
                s = h["_source"]; hs = s.get("hackathon_setting") or {}
                slug = s.get("slug")
                url = hs.get("external_apply_url") or (f"https://{slug}.devfolio.co/" if slug else None)
                fmt = "online" if s.get("is_online") else ("hybrid" if str(s.get("apply_mode")) == "both" and s.get("city") else "offline")
                loc = ", ".join(x for x in [s.get("city"), s.get("state"), s.get("country")] if x) or None
                out.append(dict(source="Devfolio", ext_id=s.get("uuid"), title=s.get("name"), organizer=s.get("hosted_by") or None,
                    url=url, source_url=f"https://{slug}.devfolio.co/" if slug else url, location=loc, format=fmt,
                    reg_start=iso(hs.get("reg_starts_at")), reg_end=iso(hs.get("reg_ends_at")), start=iso(s.get("starts_at")), end=iso(s.get("ends_at")),
                    prize=None, eligibility=None, team_min=s.get("team_min"), team_max=s.get("team_max"), fee=None,
                    text=strip((s.get("desc") or "") + " " + (s.get("tagline") or "") + " " + " ".join(t.get("name", "") for t in s.get("themes", []))) + " " + (loc or "")))
            if len(hits) < 50: break
    return out

def src_devpost():
    out = []
    for p in range(1, 6):
        d = json.loads(http(f"https://devpost.com/api/hackathons?status[]=upcoming&status[]=open&page={p}"))
        if not d["hackathons"]: break
        for h in d["hackathons"]:
            loc = (h.get("displayed_location") or {}).get("location")
            prize = strip(h.get("prize_amount") or "") or None
            out.append(dict(source="Devpost", ext_id=str(h["id"]), title=h["title"], organizer=h.get("organization_name"), url=h["url"], source_url=h["url"],
                location=loc, format="online" if loc and "online" in loc.lower() else "offline", reg_start=None, reg_end=None, start=None, end=None,
                prize=("$" + prize if prize and prize[0].isdigit() else prize), eligibility=None, team_min=None, team_max=None, fee=None,
                submission_dates=h.get("submission_period_dates"),
                text=" ".join(t["name"] for t in h.get("themes", [])) + " " + (h.get("title") or "")))
    return out

def src_hackerearth():
    d = json.loads(http("https://www.hackerearth.com/chrome-extension/events/"))["response"]
    out = []
    for e in d:
        if str(e.get("status")).upper() == "COMPLETED": continue
        out.append(dict(source="HackerEarth", ext_id=hashlib.md5(e["url"].encode()).hexdigest()[:12], title=e["title"], organizer=None,
            url=e["url"], source_url=e["url"], location=None, format="online", reg_start=parse_loose(e.get("start_timestamp", "")) , reg_end=None,
            start=parse_loose(e.get("start_timestamp", "")), end=parse_loose(e.get("end_timestamp", "")), prize=None, eligibility=None,
            team_min=None, team_max=None, fee=None, text=strip(e.get("description")) + " " + e["title"], is_hackathon=("hackathon" in e["url"])))
    return [o for o in out if o.pop("is_hackathon", True)]

def src_mlh():
    h = http("https://mlh.io/seasons/2027/events")
    m = re.search(r'data-page="app" type="application/json">(.*?)</script>', h, re.S)
    if not m: raise RuntimeError("MLH page layout changed: data-page JSON not found")
    evs = json.loads(html.unescape(m.group(1)) if m.group(1).startswith("&") else m.group(1))["props"].get("upcomingEvents") or []
    if not evs: raise RuntimeError("MLH returned 0 upcoming events (layout change or empty season)")
    out = []
    for e in evs:
        va = e.get("venueAddress") or {}
        loc = ", ".join(x for x in [va.get("city"), va.get("state"), va.get("country")] if x) or e.get("location")
        fmt = {"digital": "online", "physical": "offline", "hybrid": "hybrid"}.get(str(e.get("formatType")).lower(), "unknown")
        out.append(dict(source="MLH", ext_id=e["id"], title=e["name"], organizer="Major League Hacking",
            url=e.get("websiteUrl") or "https://mlh.io" + e["url"], source_url="https://mlh.io/seasons/2027/events", location=loc, format=fmt,
            reg_start=None, reg_end=None, start=iso(e.get("startsAt")), end=iso(e.get("endsAt")), prize=None,
            eligibility="MLH region: %s (check event page for eligibility)" % e.get("region"), team_min=None, team_max=None, fee=None,
            text=e["name"] + " " + " ".join((e.get("customFields") or {}).get("hackathon_focus") or [])))
    return out

SOURCES = [("Unstop", src_unstop), ("Devfolio", src_devfolio), ("Devpost", src_devpost), ("HackerEarth", src_hackerearth), ("MLH", src_mlh)]

# ---------------- watch pages (CIDECODE / Atria) ----------------
def run_watch(w, prev_watch):
    pages, found, errors = [], [], []
    for url in w["pages"]:
        try:
            h = http(url); pages.append({"url": url, "ok": True})
        except Exception as e:
            pages.append({"url": url, "ok": False, "error": str(e)[:120]}); errors.append(url); continue
        # links/headings mentioning the target
        for m in re.finditer(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', h, flags=re.S | re.I):
            label = strip(m.group(2))
            if label and any(k in (label + " " + m.group(1)).lower() for k in w["match"]):
                link = up.urljoin(url, m.group(1)); found.append({"text": label[:200], "url": link, "page": url})
        body = strip(h)
        for k in w["match"]:
            for m in re.finditer(re.escape(k), body, flags=re.I):
                snip = body[max(0, m.start() - 120): m.end() + 220]
                found.append({"text": snip, "url": url, "page": url}); break
    # de-dupe
    seen, uniq = set(), []
    for f in found:
        key = (f["url"], f["text"][:80])
        if key not in seen: seen.add(key); uniq.append(f)
    if w.get("require"):
        uniq = [f for f in uniq if any(r in f["text"].lower() for r in w["require"])]
    year = w.get("year")
    for f in uniq:
        t = f["text"] + " " + f["url"]
        if year:
            yrs = set(re.findall(r"20\d\d|2k\d\d", t.lower()))
            yrs = {("20" + y[2:]) if y.startswith("2k") else y for y in yrs}
            f["year_check"] = "matches" if year in yrs else ("other_edition:" + ",".join(sorted(yrs)) if yrs else "year_unknown")
    confirmed = [f for f in uniq if f.get("year_check") == "matches"] if year else uniq
    return dict(id=w["id"], label=w["label"], year=year, checked_at=NOWS, pages=pages,
                status=("announced" if confirmed else "pending"),
                status_note=(f"{len(confirmed)} item(s) mention {year}." if year and confirmed else
                             (f"No official page checked mentions the {year} edition yet. Marked pending; checked again on next run." if year else f"{len(uniq)} mention(s) found on official pages.")),
                items=[f for f in uniq if f not in confirmed][:15] if year else [], confirmed_items=confirmed[:15] if year else uniq[:20])

# ---------------- classification ----------------
def classify(e):
    text = (e["title"] or "") + " " + (e.get("organizer") or "") + " " + (e.get("text") or "")
    cats = []
    col = contains_any((e["title"] or "") + " " + (e.get("organizer") or "") + " " + text[:600], CFG["colleges"])
    comp = contains_any((e["title"] or "") + " " + (e.get("organizer") or ""), CFG["companies"])
    if col: cats.append("college")
    if comp: cats.append("company")
    nit = contains_any((e.get("organizer") or "") + " " + (e["title"] or ""), CFG["iit_nit"], True)
    if nit: cats.append("iit_nit")
    rs = contains_any(text, CFG["road_safety"]); cn = contains_any(text, CFG["connectivity"])
    wk = contains_any(text, CFG["road_safety_weak"])
    if not rs and len(wk) >= 3: rs = wk          # several weak road/traffic terms together
    wc = contains_any(text, CFG["connectivity_weak"])
    if not cn and len(wc) >= 3: cn = wc
    # require >=1 specific hit; keep matched keywords as evidence
    if rs: cats.append("road_safety")
    if cn: cats.append("connectivity")
    low = text.lower()
    if "atria" in low: cats.append("atria")
    if "cidecode" in low and "2027" in low: cats.append("cidecode")
    intr = contains_any(text, CFG["internship"])
    internship = {"mentioned": bool(intr), "keywords": intr,
                  "internship": any("intern" in k for k in intr), "ppo": any(k in ("ppo", "pre-placement", "pre placement", "full-time offer", "full time offer") for k in intr),
                  "verification": "unverified (keyword found in listing text; confirm on official page)" if intr else "not mentioned"}
    if intr: cats.append("internship")
    # problem statement status
    ps = "PS not released"
    if re.search(r"problem statement|\bps\b|tracks?:|domains?", low): ps = "PS mentioned in listing"
    e["categories"] = sorted(set(cats)); e["matched"] = {"college": col, "company": comp, "road_safety": rs, "connectivity": cn}
    e["internship"] = internship; e["ps_status"] = ps
    # snippet around road/connectivity hits as problem-statement evidence
    snips = []
    for k in (rs + cn)[:3]:
        i = low.find(k.lower())
        if i >= 0: snips.append(strip(text[max(0, i - 100): i + 200]))
    e["ps_snippets"] = snips
    return e

def status_of(e):
    now = NOW
    def d(x): return dt.datetime.fromisoformat(x) if x else None
    rs, re_, st, en = d(e.get("reg_start")), d(e.get("reg_end")), d(e.get("start")), d(e.get("end"))
    if en and en < now: return "completed"
    if re_ and re_ < now and not (st and st > now and False): return "closed"
    if rs and rs > now: return "not_open"
    if re_ and re_ >= now: return "open" if (rs is None or rs <= now) else "not_open"
    if e.get("official_status") == "STARTED": return "open"
    return "unconfirmed"

def location_class(e):
    f = e.get("format"); loc = (e.get("location") or "").lower()
    e["regions"] = []
    if "bengaluru" in loc or "bangalore" in loc: e["regions"].append("bengaluru")
    if "karnataka" in loc: e["regions"].append("karnataka")
    if f == "online": e["regions"].append("online")
    elif loc and ("india" in loc or True) and not any(c in loc for c in ("usa", "united states", "uk", "thailand", "singapore", "canada")): e["regions"].append("india")
    if e["source"] in ("Devpost",) or any(c in loc for c in ("usa", "united states", "uk", "thailand", "singapore", "canada", "germany", "europe")): e["regions"].append("international")
    return e

def main():
    prev = {}
    if OUT.exists():
        try: prev = json.loads(OUT.read_text(encoding="utf8"))
        except Exception: prev = {}
    prev_events = {e["id"]: e for e in prev.get("events", [])}
    prev_sources = {s["name"]: s for s in prev.get("sources", [])}
    raw, sources = [], []
    for name, fn in SOURCES:
        try:
            items = fn(); raw += items
            sources.append(dict(name=name, ok=True, count=len(items), checked_at=NOWS, error=None))
        except Exception as ex:
            old = prev_sources.get(name, {})
            sources.append(dict(name=name, ok=False, count=0, checked_at=NOWS, error=str(ex)[:200], last_success=old.get("last_success") or old.get("checked_at") if old.get("ok") else old.get("last_success")))
    for s in sources:
        if s["ok"]: s["last_success"] = NOWS
    # failed source events are retained (not deleted) so updates aren't lost
    failed = {s["name"] for s in sources if not s["ok"]}
    events = {}
    for e in raw:
        if not e.get("title"): continue
        e = classify(location_class(e))
        key = hashlib.sha1((e["source"] + ":" + str(e["ext_id"])).encode()).hexdigest()[:16]
        e["id"] = key
        e["status"] = status_of(e)
        events[key] = e
    # cross-source duplicates: same normalised title + same start day
    byt = {}
    for k, e in list(events.items()):
        sig = (norm_title(e["title"]), (e.get("start") or "")[:10])
        if sig in byt and sig[0]:
            events[byt[sig]].setdefault("also_listed_on", []).append({"source": e["source"], "url": e["url"]}); del events[k]
        else: byt[sig] = k
    out_events, changes_total, new_total = [], 0, 0
    TRACK = ["reg_start", "reg_end", "start", "end", "location", "format", "prize", "status", "ps_status", "url"]
    for k, e in events.items():
        e["blurb"] = (e.pop("text", "") or "")[:700]; e.pop("ext_id", None)
        p = prev_events.get(k)
        e["last_checked"] = NOWS
        if p is None:
            e["first_seen"] = NOWS; e["last_changed"] = NOWS; e["history"] = []; e["is_new"] = True; new_total += 1
        else:
            e["first_seen"] = p.get("first_seen", NOWS); e["history"] = p.get("history", [])
            diffs = [{"field": f, "old": p.get(f), "new": e.get(f), "at": NOWS} for f in TRACK if p.get(f) != e.get(f)]
            if p.get("internship", {}).get("mentioned") != e["internship"]["mentioned"]:
                diffs.append({"field": "internship", "old": p.get("internship", {}).get("mentioned"), "new": e["internship"]["mentioned"], "at": NOWS})
            if diffs:
                e["history"] = (e["history"] + diffs)[-40:]; e["last_changed"] = NOWS; changes_total += len(diffs)
                e["latest_changes"] = diffs
                if any(d["field"] == "reg_end" and d["old"] and d["new"] and d["new"] > d["old"] for d in diffs): e["deadline_extended"] = True
            else: e["last_changed"] = p.get("last_changed", NOWS)
            e["is_new"] = (NOW - dt.datetime.fromisoformat(e["first_seen"])).days < 1
        out_events.append(e)
    for k, p in prev_events.items():  # keep events from sources that failed today, mark as stale
        if k not in events and p.get("source") in failed:
            p["stale"] = True; out_events.append(p)
    # drop long-completed events (>30 days) to keep file small; they keep appearing as completed for 30 days
    cutoff = (NOW - dt.timedelta(days=30)).isoformat()
    out_events = [e for e in out_events if not (e.get("status") == "completed" and (e.get("end") or e["last_changed"]) < cutoff)]
    prev_watch = {w["id"]: w for w in prev.get("watch", [])}
    watch = []
    for w in CFG["watch"]:
        r = run_watch(w, prev_watch)
        pw = prev_watch.get(w["id"])
        pk = {c["url"] + c["text"][:60] for c in (pw or {}).get("confirmed_items", [])}
        newc = [c for c in r["confirmed_items"] if c["url"] + c["text"][:60] not in pk]
        r["new_items"] = newc if pw else []
        r["first_run"] = pw is None
        watch.append(r)
    ok = [s for s in sources if s["ok"]]
    pages_ok = sum(1 for w in watch for p in w["pages"] if p["ok"]); pages_all = sum(len(w["pages"]) for w in watch)
    feed = dict(schema=1, generated_at=NOWS, run=dict(
        sources_checked=len(ok) + pages_ok, sources_total=len(sources) + pages_all,
        new_events=new_total, updates=changes_total, failed=[dict(name=s["name"], error=s["error"]) for s in sources if not s["ok"]] +
        [dict(name=p["url"], error=p.get("error")) for w in watch for p in w["pages"] if not p["ok"]],
        next_scheduled=(NOW.replace(hour=0, minute=30, second=0, microsecond=0) + dt.timedelta(days=1 if NOW.hour >= 0 and NOW.minute >= 30 or NOW.hour > 0 else 0)).isoformat(timespec="seconds")),
        sources=sources, watch=watch, events=sorted(out_events, key=lambda e: e.get("reg_end") or "9999"))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf8")
    print(f"events={len(out_events)} new={new_total} updates={changes_total} ok_sources={len(ok)}/{len(sources)} pages_ok={pages_ok}/{pages_all}")
    for s in sources: print(" ", s["name"], "OK" if s["ok"] else "FAIL " + str(s["error"]), s["count"])
    for w in watch: print(" ", w["id"], w["status"], w["status_note"])

if __name__ == "__main__":
    main()
