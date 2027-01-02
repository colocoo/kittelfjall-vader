#!/usr/bin/env python3
"""Fetch Kittelfjäll weather data, generate HTML, publish/update on Litehost.

Idempotent: first run publishes and saves project id/URL in state.json
next to this script; later runs update the same project (same URL).
Only public weather data. No API keys.
"""
import html as html_lib
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
STATE = HERE / "state.json"
HTML_OUT = HERE / "_site" / "index.html"
HISTORY = HERE / "history.json"
TZ = ZoneInfo("Europe/Stockholm")
TITLE = "Kittelfjäll väder – Borkalia"
SLUG = "kittelfjall-vader"

WC_URL = "https://app.weathercloud.net/device/values?code=8649194576"
WC_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://app.weathercloud.net/",
}
SMHI_URL = ("https://opendata-download-metobs.smhi.se/api/version/latest/"
            "parameter/8/station/155770/period/latest-months/data.json")
YR_URL = ("https://api.met.no/weatherapi/locationforecast/2.0/compact"
          "?lat=65.236&lon=15.464&altitude=622")
YR_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KittelfjallVader/1.0; +https://example.org)"}

CAMS = [
    ("Borkan", "borkan", "https://kittelfjall.com/webbkamera/borkan"),
    ("Jan Express", "jan-express", "https://kittelfjall.com/webbkamera/jan-express"),
    ("Hotelliften", "hotelliften", "https://kittelfjall.com/webbkamera/hotelliften"),
]


def fetch_cam_frames():
    """Grab one JPEG frame from each camera's MJPEG stream.

    Returns {slug: True} for cameras whose frame was saved to _site.
    """
    got = {}
    out_dir = HERE / "_site"
    out_dir.mkdir(parents=True, exist_ok=True)
    for _name, slug, _page in CAMS:
        try:
            req = urllib.request.Request(
                f"https://sport.kittelfjall.com/{slug}.mjpg",
                headers={"User-Agent": "Mozilla/5.0"})
            data = b""
            with urllib.request.urlopen(req, timeout=15) as r:
                while b"\xff\xd9" not in data and len(data) < 500000:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    data += chunk
            start = data.find(b"\xff\xd8")
            end = data.find(b"\xff\xd9", start)
            if start < 0 or end < 0:
                raise ValueError("no JPEG frame in stream")
            (out_dir / f"cam-{slug}.jpg").write_bytes(data[start:end + 2])
            got[slug] = True
        except Exception as e:
            print(f"camera {slug} failed: {e}", file=sys.stderr)
    return got


def fetch_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def fmt(v, dec=1):
    if v is None:
        return "–"
    return f"{v:.{dec}f}".replace(".", ",")


def compass(deg):
    if deg is None:
        return ""
    dirs = ["N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO",
            "S", "SSV", "SV", "VSV", "V", "VNV", "NV", "NNV"]
    return dirs[int((deg % 360) / 22.5 + 0.5) % 16]


def icon(name, size=20):
    paths = {
        "temp": '<path d="M10 4a2 2 0 0 1 4 0v9.3a4.5 4.5 0 1 1-4 0z"/><circle cx="12" cy="17.5" r="1.6" fill="currentColor" stroke="none"/>',
        "wind": '<path d="M3 8h9a3 3 0 1 0-3-3"/><path d="M2 12h13a3 3 0 1 1-3 3"/><path d="M3 16h6"/>',
        "drop": '<path d="M12 3c3.5 4.2 6 7.6 6 10.5a6 6 0 1 1-12 0C6 10.6 8.5 7.2 12 3z"/>',
        "gauge": '<path d="M4 14a8 8 0 1 1 16 0"/><path d="M12 14l4-4"/><path d="M2 20h20"/>',
        "rain": '<path d="M7 15a5 5 0 1 1 .9-9.9A6 6 0 0 1 19.5 7 4 4 0 0 1 18 15z"/><path d="M8 18l-1 2M12.5 18l-1 2M17 18l-1 2"/>',
        "snow": '<path d="M12 2v20M4 6l16 12M20 6L4 18M12 2l-2 3m2-3 2 3M12 22l-2-3m2 3 2-3"/>',
        "mountain": '<path d="M3 20L10 6l4 7 2.5-3.5L21 20z"/><path d="M10 6l-1.5 3h3z"/>',
        "aurora": '<path d="M4 4c4 6 12 2 16 8"/><path d="M4 9c4 6 12 2 16 8" opacity=".55"/><path d="M5 21l3-5 3 4 2-3 6 4z"/>',
        "camera": '<rect x="3" y="7" width="18" height="13" rx="2"/><circle cx="12" cy="13.5" r="3.5"/><path d="M8 7l1.5-3h5L16 7"/>',
        "chart": '<path d="M3 20h18"/><path d="M4 16l5-6 4 3 6-8"/>',
        "warn": '<path d="M12 3L2 21h20z"/><path d="M12 10v5"/><circle cx="12" cy="18" r=".8" fill="currentColor"/>',
        "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    }
    return (f'<svg class="ic" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{paths[name]}</svg>')


AVALANCHE_URL = "https://www.lavinprognoser.se/oversikt-alla-omraden/sodra_lapplandsfjallen/"
AVALANCHE_LEVELS = {1: ("Liten", "#57a773"), 2: ("Måttlig", "#e8c832"),
                    3: ("Betydande", "#e07b2a"), 4: ("Stor", "#d63a2f"),
                    5: ("Mycket stor", "#8e1f1f")}


def get_avalanche():
    """Current danger level for Södra Lapplandsfjällen from lavinprognoser.se.

    The area page embeds its data as window.__model JSON; forecast.risk is the
    EAWS level 1-5 (0 = not assessed). Returns None on any failure so the page
    shows 'Ej bedömd' instead of guessing.
    """
    try:
        req = urllib.request.Request(AVALANCHE_URL, headers={
            "User-Agent": "Mozilla/5.0 (compatible; KittelfjallVader/1.0)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode("utf-8", "ignore")
        m = re.search(r"window\.__model\s*=\s*(\{.*?\});?\s*</script>", body, re.S)
        if not m:
            return None
        model = json.loads(m.group(1))
        fc = (model.get("content") or {}).get("forecast") or {}
        risk = fc.get("risk")
        if risk not in AVALANCHE_LEVELS:
            return None
        problems = []
        for p in ((fc.get("avalancheProblem") or {}).get("problems") or []):
            title = (p.get("description") or {}).get("title")
            if title and title not in problems:
                problems.append(title)
        return {"risk": risk, "label": fc.get("riskLabel") or AVALANCHE_LEVELS[risk][0],
                "valid_from": fc.get("validFrom"), "valid_to": fc.get("validTo"),
                "heading": fc.get("assessmentHeading"), "problems": problems}
    except Exception as e:
        print(f"Avalanche failed: {e}", file=sys.stderr)
        return None


SYMBOLS = {
    "clearsky": "klart", "fair": "mest klart", "partlycloudy": "halvklart",
    "cloudy": "mulet", "fog": "dimma", "lightrain": "lätt regn",
    "rain": "regn", "heavyrain": "kraftigt regn", "lightsnow": "lätt snöfall",
    "snow": "snöfall", "heavysnow": "kraftigt snöfall",
    "lightrainshowers": "lätta regnskurar", "rainshowers": "regnskurar",
    "lightsnowshowers": "lätta snöbyar", "snowshowers": "snöbyar",
    "sleet": "snöblandat regn", "lightsleet": "lätt snöblandat regn",
}


def symbol_text(code):
    if not code:
        return ""
    base = code.split("_")[0]
    return SYMBOLS.get(base, base)



MONTHS = ["jan","feb","mar","apr","maj","jun","jul","aug","sep","okt","nov","dec"]
WEEKDAYS = ["mån","tis","ons","tors","fre","lör","sön"]

def load_history():
    if HISTORY.exists():
        try:
            return json.loads(HISTORY.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def save_history(hist, station, yr_hourly=None):
    cutoff = station["epoch"] - 8*86400
    hist = [h for h in hist if h.get("epoch",0) >= cutoff]
    # YR forecast bucket for the hour containing the station reading.
    # The station rain gauge does not register snow, so the calculated
    # snow depth is built from the YR precipitation forecast instead:
    # each run stores the forecast for the current hour, later runs in
    # the same hour overwrite it with a fresher forecast, and once the
    # hour has passed its last stored forecast is the one that counts.
    bucket = None
    for b in (yr_hourly or []):
        if b["epoch"] <= station["epoch"] < b["epoch"] + 3600:
            bucket = b
            break
    entry = {
        "epoch": station["epoch"], "temp": station.get("temp"),
        "wspd": station.get("wspd"), "wspdhi": station.get("wspdhi"),
        "hum": station.get("hum"), "bar": station.get("bar"),
        "rain": station.get("rain"),
    }
    if bucket is not None:
        entry["yr_hour"] = bucket["epoch"]
        entry["yr_precip"] = bucket.get("precip")
        entry["yr_temp"] = bucket.get("temp")
        entry["yr_symbol"] = bucket.get("symbol_code") or ""
    if not hist or hist[-1].get("epoch") != station["epoch"]:
        hist.append(entry)
    elif bucket is not None:
        # Same station reading as last run: still refresh the YR bucket.
        hist[-1].update({k: entry[k] for k in entry if k.startswith("yr_")})
    HISTORY.write_text(json.dumps(hist), encoding="utf-8")
    return hist

def svg_chart(points, color, unit, height=110):
    """points: list of (epoch, value). Simple inline SVG line chart."""
    pts = [(e,v) for e,v in points if v is not None]
    if len(pts) < 2:
        return '<p class="muted">Historik byggs upp från nu, grafen fylls på efter hand.</p>'
    w, h, pad = 520, height, 28
    es = [p[0] for p in pts]; vs = [p[1] for p in pts]
    emin, emax = min(es), max(es)
    vmin, vmax = min(vs), max(vs)
    if vmax - vmin < 1: vmax, vmin = vmax+0.5, vmin-0.5
    def x(e): return pad + (e-emin)/max(1,(emax-emin))*(w-2*pad)
    def y(v): return h-18 - (v-vmin)/(vmax-vmin)*(h-36)
    line = " ".join(f"{x(e):.1f},{y(v):.1f}" for e,v in pts)
    t0 = datetime.fromtimestamp(emin, tz=timezone.utc).astimezone(TZ)
    t1 = datetime.fromtimestamp(emax, tz=timezone.utc).astimezone(TZ)
    fmt_t = lambda t: t.strftime("%H:%M") if (emax-emin) <= 90000 else f"{WEEKDAYS[t.weekday()]} {t.day} {MONTHS[t.month-1]}"
    return (f'<svg viewBox="0 0 {w} {h}" style="width:100%;height:auto" role="img">'
            f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="2"/>'
            f'<text x="{pad}" y="14" fill="#a9c0cf" font-size="12">max {fmt(max(vs))} {unit}</text>'
            f'<text x="{pad}" y="{h-22}" fill="#a9c0cf" font-size="12">min {fmt(min(vs))} {unit}</text>'
            f'<text x="{pad}" y="{h-4}" fill="#a9c0cf" font-size="11">{fmt_t(t0)}</text>'
            f'<text x="{w-pad}" y="{h-4}" fill="#a9c0cf" font-size="11" text-anchor="end">{fmt_t(t1)}</text>'
            f'</svg>')

def snow_calc(hist, snow):
    """snow: (cm, date_str, epoch).

    Calculated depth = SMHI measurement + YR forecast precipitation
    since that measurement, converted to snow in cold weather, minus
    a little compaction. Forecast buckets are stored per hour in the
    history (see save_history); the last forecast stored for an hour
    is the one that counts, so no hour is counted twice. The current
    partial hour counts in proportion to how much of it has passed.
    """
    if not snow:
        return None
    cm, sdate, sepoch = snow
    buckets = {}
    for hrec in hist:
        hour = hrec.get("yr_hour")
        if hour is not None and hrec.get("yr_precip") is not None:
            buckets[hour] = hrec  # later runs overwrite: freshest forecast
    now_epoch = hist[-1]["epoch"] if hist else sepoch

    def snow_cm(rec, fraction):
        precip = rec.get("yr_precip") or 0
        temp = rec.get("yr_temp")
        symbol = rec.get("yr_symbol") or ""
        if precip <= 0 or fraction <= 0:
            return 0.0
        if not ((temp is not None and temp < 1) or "snow" in symbol):
            return 0.0  # forecast as rain, not snow
        factor = 1.0
        if temp is not None and temp < 0:
            factor = 1.0 + min(0.5, -temp / 10 * 0.5)
        return precip * fraction * factor  # mm -> cm of snow

    def added_between(start_epoch, end_epoch):
        total = 0.0
        for hour, rec in buckets.items():
            if hour + 3600 <= start_epoch or hour > end_epoch:
                continue
            # Fraction of this forecast hour inside [start, end].
            lo = max(hour, start_epoch)
            hi = min(hour + 3600, end_epoch)
            if hi > lo:
                total += snow_cm(rec, (hi - lo) / 3600)
        return total

    first_bucket = min(buckets) if buckets else None
    covered = first_bucket is not None and first_bucket <= now_epoch
    # Full cover means forecast buckets reach back to the SMHI reading.
    full = bool(covered and first_bucket <= sepoch + 3600)
    added = added_between(sepoch, now_epoch) if covered else 0.0
    # Compaction 0.5 cm/day, max 3 cm, only over the covered period:
    # before forecast coverage starts, unknown snowfall offsets it.
    cover_start = max(sepoch, first_bucket) if covered else now_epoch
    days = max(0.0, (now_epoch - cover_start) / 86400)
    calc = cm + added - min(3.0, 0.5 * days) if covered else cm
    new24 = None
    if covered and first_bucket <= now_epoch - 23 * 3600:
        new24 = added_between(now_epoch - 86400, now_epoch)
    return {
        "calc": max(0.0, calc), "added": added, "covered": covered,
        "new24": new24, "full": full,
        "first_bucket": first_bucket,
        "stale_days": max(0.0, (now_epoch - sepoch) / 86400),
    }

def get_aurora(yr_cloud):
    try:
        d = fetch_json("https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json",
                       {"User-Agent": "Mozilla/5.0 (compatible; KittelfjallVader/1.0)"})
        now = datetime.now(timezone.utc)
        tonight = []
        for row in d:
            t = datetime.fromisoformat(row["time_tag"]).replace(tzinfo=timezone.utc)
            local = t.astimezone(TZ)
            if now <= t <= now + timedelta(hours=30) and (local.hour >= 16 or local.hour <= 3):
                tonight.append((t, float(row["kp"])))
        if not tonight:
            return None
        best_t, best_kp = max(tonight, key=lambda x: x[1])
        cloud = yr_cloud  # percent or None
        if best_kp >= 4 and (cloud is None or cloud < 50):
            chance = "god"
        elif best_kp >= 3 and (cloud is None or cloud < 75):
            chance = "måttlig"
        else:
            chance = "dålig"
        bl = best_t.astimezone(TZ)
        return {"kp": best_kp, "chance": chance, "cloud": cloud,
                "best": f"{WEEKDAYS[bl.weekday()]} kl. {bl.strftime('%H:%M')}"}
    except Exception as e:
        print(f"Aurora failed: {e}", file=sys.stderr)
        return None

def get_stats():
    try:
        return fetch_json("https://app.weathercloud.net/device/stats?code=8649194576", WC_HEADERS)
    except Exception as e:
        print(f"Stats failed: {e}", file=sys.stderr)
        return None

def build_html(station, snow, yr, now, hist=None, aurora=None, stats=None, snow_incoming=False, avalanche=None, cams=None, roads=None):
    obs = datetime.fromtimestamp(station["epoch"], tz=timezone.utc).astimezone(TZ)
    obs_str = obs.strftime("%H:%M")
    obs_date = obs.strftime("%-d %b").lower()
    updated_str = now.strftime("%H:%M")

    wind = station.get("wspd")
    gust = station.get("wspdhi")
    wdir = station.get("wdir")
    if wind:
        wind_txt = f"{fmt(wind)} m/s {compass(wdir)}"
        if gust and gust > wind:
            wind_txt += f", byar {fmt(gust)} m/s"
    else:
        wind_txt = "lugnt"

    snow_html = ""
    if snow:
        cm, sdate = snow[0], snow[1]
        calc = snow_calc(hist or [], snow)
        calc_html = ""
        if calc:
            new24 = (f"<p>Beräknad nysnö senaste dygnet: ca {fmt(calc['new24'],0)} cm.</p>"
                     if calc["new24"] is not None else "")
            if calc.get("full"):
                note = ""
            elif calc.get("first_bucket"):
                fb = datetime.fromtimestamp(calc["first_bucket"], tz=timezone.utc).astimezone(TZ)
                fb_str = f"{fb.day} {MONTHS[fb.month-1]} kl. {fb.strftime('%H:%M')}"
                note = (f"<p class=\"muted\">Beräkningen bygger på YR-prognos från och med {fb_str}. "
                        "Snö som fallit före det ingår inte, så värdet kan underskatta "
                        "tills SMHI mäter igen.</p>")
            else:
                note = ("<p class=\"muted\">Beräkningen startar nu och fylls på "
                        "med YR:s nederbördsprognos.</p>")
            calc_html = f"""
      <div class="grid" style="margin-top:10px">
        <div><div class="label">Uppmätt · SMHI {sdate}</div><div class="value">{cm:.0f} cm</div></div>
        <div><div class="label">Beräknat nu</div><div class="value">ca {calc['calc']:.0f} cm</div></div>
      </div>
      {new24}{note}
      <p class="muted">Beräknat värde: SMHI-mätningen plus YR:s nederbördsprognos sedan dess, omvandlad till snö vid kyla, minus lite packning. Prognosbaserad uppskattning, inte mätning. SMHI station Kittelfjäll D mäter en gång per dygn.</p>"""
        snow_inner = calc_html
    else:
        snow_inner = '<p class="muted">Snödjup saknas just nu.</p>'

    # avalanche danger scale 1-5, coloured blocks, current level highlighted
    risk = avalanche["risk"] if avalanche else None
    blocks = ""
    for lvl in range(1, 6):
        name, color = AVALANCHE_LEVELS[lvl]
        active = " active" if lvl == risk else ""
        blocks += (f'<div class="lvl{active}" style="--c:{color}" title="{lvl} {name}">'
                   f'<span class="lvlnum">{lvl}</span><span class="lvlname">{name}</span></div>')
    if avalanche:
        esc = html_lib.escape
        prob = (f"<p>Huvudproblem: <strong>{esc(', '.join(avalanche['problems']))}</strong></p>"
                if avalanche.get("problems") else "")
        head = f"<p>{esc(avalanche['heading'])}</p>" if avalanche.get("heading") else ""
        valid = (f'<p class="muted">{icon("clock", 14)} Gäller {esc(avalanche["valid_from"] or "")} '
                 f'till {esc(avalanche["valid_to"] or "")}.</p>'
                 if avalanche.get("valid_to") else "")
        ava_inner = f"""
      <div class="avahead">
        <div class="avabadge" style="background:{AVALANCHE_LEVELS[risk][1]}">{risk}</div>
        <div><div class="avalabel">{esc(avalanche['label'])} lavinfara</div>
        <div class="muted">Södra Lapplandsfjällen</div></div>
      </div>
      <div class="scale">{blocks}</div>
      {head}{prob}{valid}"""
    else:
        ava_inner = f"""
      <div class="avahead">
        <div class="avabadge" style="background:#5b7183">–</div>
        <div><div class="avalabel">Ej bedömd</div>
        <div class="muted">Södra Lapplandsfjällen</div></div>
      </div>
      <div class="scale">{blocks}</div>
      <p class="muted">Ingen aktuell bedömning kunde hämtas just nu.</p>"""
    snow_html = f"""
    <section class="card">
      <h2>{icon("snow")} Snödjup &amp; lavinprognos</h2>
      {snow_inner}
      <div class="divider"></div>
      <h3>{icon("mountain")} Lavinfara</h3>
      {ava_inner}
      <p><a href="{AVALANCHE_URL}">Hela lavinprognosen på lavinprognoser.se</a></p>
    </section>"""


    # road conditions on the way here
    road_html = ""
    if roads:
        esc = html_lib.escape
        items = ""
        for label, road, hits in roads:
            if hits:
                lines = ""
                for loc, cond, info, mod in hits:
                    upd = ""
                    if mod:
                        try:
                            upd = " · uppdaterat " + datetime.fromisoformat(
                                mod.replace("Z", "+00:00")).astimezone(TZ).strftime("%H:%M")
                        except Exception:
                            upd = ""
                    detail = esc(cond)
                    if info:
                        detail += f" ({esc(info)})"
                    lines += f"<p>{esc(loc)}: {detail}{upd}</p>"
                items += f"<h3>{esc(label)} · väg {esc(road)}</h3>{lines}"
            else:
                items += (f"<h3>{esc(label)} · väg {esc(road)}</h3>"
                          f'<p class="muted">Ingen väglagsbedömning från Trafikverket för den här sträckan.</p>')
        road_html = f"""
    <section class="card">
      <h2>{icon("warn")} Väglag på vägen hit</h2>
      {items}
      <p class="muted">Källa: Trafikverket. Bedömningarna gäller större vägar, mindre vägar kan sakna bedömning.</p>
    </section>"""

    # warnings
    warns = []
    if station.get("temp") is not None and station["temp"] < -20:
        warns.append(f"Mycket kallt: {fmt(station['temp'])}° vid stugan.")
    if station.get("wspdhi") and station["wspdhi"] > 15:
        warns.append(f"Hårda vindbyar: {fmt(station['wspdhi'])} m/s.")
    if snow_incoming:
        warns.append("Snöfall på väg enligt YR det närmaste dygnet.")
    warn_html = ""
    if warns:
        items = "".join(f"<p>{w}</p>" for w in warns)
        warn_html = f'<section class="card warn"><h2>{icon("warn")} Vädervarning</h2>{items}</section>'

    # history charts
    hist = hist or []
    now_epoch = station["epoch"]
    h24 = [(h["epoch"], h.get("temp")) for h in hist if h["epoch"] >= now_epoch-86400]
    h7 = [(h["epoch"], h.get("temp")) for h in hist if h["epoch"] >= now_epoch-7*86400]
    w24 = [(h["epoch"], h.get("wspd")) for h in hist if h["epoch"] >= now_epoch-86400]
    day_minmax = ""
    if stats and stats.get("temp_day_min") and stats.get("temp_day_max"):
        day_minmax = (f"<p>I dag hittills: lägst {fmt(stats['temp_day_min'][1])}°, "
                      f"högst {fmt(stats['temp_day_max'][1])}°.</p>")
    hist_note = ""
    if len(hist) < 10:
        hist_note = '<p class="muted">Historiken byggs upp från nu, graferna fylls på efter hand. Fullt dygn efter ett dygn, full vecka efter en vecka.</p>'
    hist_html = f"""
    <section class="card">
      <h2>{icon("chart")} Historik</h2>
      {day_minmax}{hist_note}
      <p class="muted">Temperatur senaste dygnet</p>
      {svg_chart(h24, "#7fc4e8", "°")}
      <p class="muted">Vind senaste dygnet</p>
      {svg_chart(w24, "#9fd48a", "m/s")}
      <p class="muted">Temperatur senaste 7 dygnen</p>
      {svg_chart(h7, "#7fc4e8", "°")}
    </section>"""

    # aurora
    if aurora:
        cloud_txt = f", molnighet ca {aurora['cloud']:.0f} % enligt YR" if aurora.get("cloud") is not None else ""
        aurora_html = f"""
    <section class="card">
      <h2>{icon("aurora")} Norrsken i natt</h2>
      <p>Chans: <strong>{aurora['chance']}</strong>. Kp-prognos upp till {fmt(aurora['kp'])}{cloud_txt}. Bästa tid runt {aurora['best']}.</p>
      <p class="muted">Bedömning från NOAA Kp-prognos och YR molnighet. Norrsken syns bäst i mörker utan moln.</p>
    </section>"""
    else:
        aurora_html = """
    <section class="card">
      <h2>{icon("aurora")} Norrsken</h2>
      <p><a href="https://www.swpc.noaa.gov/products/aurora-30-minute-forecast">Se norrskensprognos hos NOAA</a></p>
    </section>"""

    cam_items = ""
    for name, slug, page in CAMS:
        if cams and cams.get(slug):
            cam_items += f"""
      <figure class="cam">
        <a href="{page}"><img src="cam-{slug}.jpg" alt="Webbkamera {name}" loading="lazy"></a>
        <figcaption><a href="{page}">{name}</a></figcaption>
      </figure>"""
        else:
            cam_items += f"""
      <figure class="cam">
        <figcaption><a href="{page}">{name}</a></figcaption>
      </figure>"""
    cam_html = f"""
  <section class="card">
    <h2>{icon("camera")} Webbkameror</h2>
    <p class="muted">Bilder hämtade kl. {now.strftime("%H:%M")}, uppdateras var 10:e minut. Tryck på en bild för live hos kittelfjall.com.</p>
    {cam_items}
  </section>"""

    yr_rows = ""
    if yr:
        for row in yr:
            yr_rows += (f"<tr><td>{row['time']}</td><td>{fmt(row['temp'],0)}°</td>"
                        f"<td>{row['symbol']}</td><td>{fmt(row['wind'],0)} m/s</td>"
                        f"<td>{fmt(row['precip'])} mm</td></tr>\n")
        yr_html = f"""
    <section class="card">
      <h2>{icon("rain")} Prognos från YR</h2>
      <p class="muted">Detta är en prognos, inte mätningar.</p>
      <table>
        <tr><th>Tid</th><th>Temp</th><th>Väder</th><th>Vind</th><th>Nederbörd</th></tr>
        {yr_rows}
      </table>
    </section>"""
    else:
        yr_html = ""

    return f"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="300">
<title>Kittelfjäll väder – Borkalia</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0;
         padding: 18px 14px 28px; color: #eef4f8; min-height: 100vh;
         background: linear-gradient(180deg, #0a1a29 0%, #0e2a3f 45%, #123650 100%); }}
  main {{ max-width: 560px; margin: 0 auto; }}
  h1 {{ font-size: 1.55rem; margin: 0 0 2px; letter-spacing: .01em; }}
  .sub {{ color: #9db8c9; margin: 0 0 16px; }}
  .card {{ background: rgba(23,51,74,.82); border: 1px solid rgba(127,196,232,.16);
           border-radius: 18px; padding: 18px; margin-bottom: 14px;
           box-shadow: 0 8px 24px rgba(0,0,0,.28); }}
  .card h2 {{ font-size: .95rem; margin: 0 0 10px; color: #b9d2e2; text-transform: uppercase;
              letter-spacing: .07em; display: flex; align-items: center; gap: 8px; }}
  .card h3 {{ font-size: .95rem; margin: 0 0 10px; color: #b9d2e2; text-transform: uppercase;
              letter-spacing: .07em; display: flex; align-items: center; gap: 8px; }}
  .ic {{ vertical-align: -3px; flex: none; }}
  .temp {{ font-size: 5.2rem; font-weight: 750; line-height: 1; letter-spacing: -.02em; }}
  .muted {{ color: #9db8c9; font-size: .9rem; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }}
  .grid > div {{ background: rgba(10,28,42,.55); border: 1px solid rgba(127,196,232,.10);
                 border-radius: 12px; padding: 11px 12px; }}
  .grid .label {{ color: #9db8c9; font-size: .78rem; text-transform: uppercase;
                  letter-spacing: .05em; display: flex; align-items: center; gap: 6px; }}
  .grid .value {{ font-size: 1.3rem; font-weight: 650; margin-top: 3px; }}
  .divider {{ border-top: 1px solid rgba(127,196,232,.18); margin: 16px 0; }}
  .avahead {{ display: flex; align-items: center; gap: 14px; margin-bottom: 12px; }}
  .avabadge {{ width: 58px; height: 58px; border-radius: 14px; flex: none;
               display: flex; align-items: center; justify-content: center;
               font-size: 2rem; font-weight: 800; color: #10222f;
               box-shadow: 0 4px 14px rgba(0,0,0,.35); }}
  .avalabel {{ font-size: 1.35rem; font-weight: 700; }}
  .scale {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 12px; }}
  .lvl {{ border-radius: 10px; padding: 8px 2px 7px; text-align: center;
          background: var(--c); color: #10222f; opacity: .32; }}
  .lvl.active {{ opacity: 1; outline: 2px solid #fff; outline-offset: 1px;
                 box-shadow: 0 4px 14px rgba(0,0,0,.4); }}
  .lvlnum {{ display: block; font-size: 1.25rem; font-weight: 800; line-height: 1.1; }}
  .lvlname {{ display: block; font-size: .62rem; font-weight: 650; text-transform: uppercase;
              letter-spacing: .02em; }}
  .warn {{ background: rgba(90,52,19,.9); }}
  .warn h2 {{ color: #f5c98a; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .95rem; }}
  th, td {{ text-align: left; padding: 7px 4px; border-bottom: 1px solid rgba(127,196,232,.14); }}
  th {{ color: #9db8c9; font-weight: 600; }}
  a {{ color: #8fd0f2; }}
  ul {{ margin: 0; padding-left: 18px; line-height: 1.9; }}
  .cam {{ margin: 0 0 14px; }}
  .cam:last-child {{ margin-bottom: 2px; }}
  .cam img {{ width: 100%; display: block; border-radius: 12px;
              border: 1px solid rgba(127,196,232,.16); }}
  .cam figcaption {{ margin-top: 6px; font-weight: 650; }}
  footer {{ color: #9db8c9; font-size: .85rem; text-align: center; margin: 18px 0 6px; }}
</style>
</head>
<body>
<main>
  <h1>Borkalia · Kittelfjäll</h1>
  <p class="sub">Väderstation IKITTE5 · 622 m ö.h.</p>

  <section class="card">
    <div class="temp">{fmt(station.get('temp'))}°</div>
    <p>Känns som {fmt(station.get('chill'))}°</p>
    <p class="muted">Uppmätt kl. {obs_str} den {obs_date} vid stugan.</p>
    <div class="grid">
      <div><div class="label">{icon("wind",15)} Vind</div><div class="value">{wind_txt}</div></div>
      <div><div class="label">{icon("drop",15)} Luftfuktighet</div><div class="value">{fmt(station.get('hum'),0)} %</div></div>
      <div><div class="label">{icon("temp",15)} Daggpunkt</div><div class="value">{fmt(station.get('dew'))}°</div></div>
      <div><div class="label">{icon("gauge",15)} Lufttryck</div><div class="value">{fmt(station.get('bar'),0)} hPa</div></div>
      <div><div class="label">{icon("rain",15)} Nederbörd i dag</div><div class="value">{fmt(station.get('rain'))} mm</div></div>
    </div>
  </section>
{warn_html}
{snow_html}
{road_html}
{hist_html}
{aurora_html}
{yr_html}

{cam_html}

  <section class="card">
    <h2>{icon("gauge")} Stationen</h2>
    <p><a href="https://app.weathercloud.net/home#8649194576">Se stationen hos WeatherCloud</a></p>
  </section>

  <footer>
    Sidan uppdateras automatiskt var 5:e minut.<br>
    Senast uppdaterad kl. {updated_str}. Stationsvärden från WeatherCloud,
    snödjup från SMHI, prognos från YR (MET Norway), lavinprognos från Naturvårdsverket.
  </footer>
</main>
</body>
</html>
"""


def get_snow():
    try:
        d = fetch_json(SMHI_URL)
        vals = [v for v in d.get("value", []) if v.get("value") not in (None, "")]
        if not vals:
            return None
        last = vals[-1]
        cm = float(last["value"]) * 100
        dt = datetime.fromtimestamp(last["date"] / 1000, tz=timezone.utc).astimezone(TZ)
        months = ["jan", "feb", "mar", "apr", "maj", "jun",
                  "jul", "aug", "sep", "okt", "nov", "dec"]
        return cm, f"{dt.day} {months[dt.month-1]}", last["date"]/1000
    except Exception as e:
        print(f"SMHI snow failed: {e}", file=sys.stderr)
        return None


def get_yr():
    try:
        d = fetch_json(YR_URL, YR_HEADERS)
        rows = []
        hourly = []
        now = datetime.now(timezone.utc)
        for ts in d["properties"]["timeseries"]:
            t = datetime.fromisoformat(ts["time"].replace("Z", "+00:00"))
            if t + timedelta(hours=1) <= now:
                continue
            det = ts["data"]["instant"]["details"]
            nxt1 = ts["data"].get("next_1_hours") or {}
            if nxt1:
                # Forecast bucket for the hour starting at t, used for
                # the calculated snow depth (see save_history).
                hourly.append({
                    "epoch": t.timestamp(),
                    "precip": (nxt1.get("details") or {}).get("precipitation_amount", 0),
                    "temp": det.get("air_temperature"),
                    "symbol_code": (nxt1.get("summary") or {}).get("symbol_code") or "",
                })
            if t < now:
                continue
            nxt = nxt1 or ts["data"].get("next_6_hours") or {}
            rows.append({
                "cloud": det.get("cloud_area_fraction"),
                "epoch": t.timestamp(),
                "symbol_code": (nxt.get("summary") or {}).get("symbol_code") or "",
                "time": ["mån","tis","ons","tors","fre","lör","sön"][t.astimezone(TZ).weekday()] + t.astimezone(TZ).strftime(" %H:%M"),
                "temp": det.get("air_temperature"),
                "wind": det.get("wind_speed"),
                "symbol": symbol_text((nxt.get("summary") or {}).get("symbol_code")),
                "precip": (nxt.get("details") or {}).get("precipitation_amount", 0),
            })
            if len(rows) >= 24:
                break
        # every 3rd hour to keep it readable: keep 0,3,6,9 plus next day morning
        picked = rows[::3][:8]
        # cloud cover tonight (16-03 local) and snow incoming next 24h
        clouds = [r["cloud"] for r in rows[:24] if r.get("cloud") is not None
                  and (datetime.fromtimestamp(r["epoch"], tz=timezone.utc).astimezone(TZ).hour >= 16
                       or datetime.fromtimestamp(r["epoch"], tz=timezone.utc).astimezone(TZ).hour <= 3)]
        cloud_tonight = sum(clouds)/len(clouds) if clouds else None
        snow_incoming = any("snow" in r["symbol_code"] and (r["precip"] or 0) >= 0.5 for r in rows[:24])
        return picked, cloud_tonight, snow_incoming, hourly
    except Exception as e:
        print(f"YR failed: {e}", file=sys.stderr)
        return None, None, False, []



# Road segments on the way to Kittelfjäll: (label, road number, place names
# that must appear in Trafikverket's LocationText for the segment to count).
ROAD_SEGMENTS = [
    ("Luleå–Älvsbyn", "94", ["Luleå", "Antnäs", "Klöverträsk", "Älvsbyn"]),
    ("Boden–Älvsbyn", "356", ["Boden", "Brännberg", "Vändträsk", "Älvsbyn"]),
    ("Älvsbyn–Arvidsjaur", "94", ["Älvsbyn", "Korsträsk", "Vistträsk", "Arvidsjaur"]),
    ("Arvidsjaur–Sorsele", "E45", ["Arvidsjaur", "Slagnäs", "Sorsele"]),
    ("Sorsele–Storuman", "E45", ["Sorsele", "Blattnicksele", "Storuman"]),
    ("Storuman–Slussfors", "E12", ["Storuman", "Slussfors"]),
    ("Slussfors–Dikanäs", "1067", ["Slussfors", "Dikanäs"]),
    ("Dikanäs–Kittelfjäll", "1088", ["Dikanäs", "Kittelfjäll"]),
]


def get_roads():
    """Road conditions from Trafikverket for the route to Kittelfjäll.

    Needs TRAFIKVERKET_API_KEY in the environment (GitHub secret).
    Returns list of (label, road, [(location, condition, info, updated)]).
    """
    key = (os.environ.get("TRAFIKVERKET_API_KEY") or "").strip()
    if not key:
        return None
    def ask(filter_xml):
        query = f"""<REQUEST>
  <LOGIN authenticationkey="{key}"/>
  <QUERY objecttype="RoadCondition" schemaversion="1.2" limit="2000">
    {filter_xml}
    <INCLUDE>RoadNumber</INCLUDE>
    <INCLUDE>LocationText</INCLUDE>
    <INCLUDE>ConditionText</INCLUDE>
    <INCLUDE>ConditionInfo</INCLUDE>
    <INCLUDE>ModifiedTime</INCLUDE>
    <INCLUDE>Counties</INCLUDE>
  </QUERY>
</REQUEST>"""
        req = urllib.request.Request(
            "https://api.trafikinfo.trafikverket.se/v2/data.json",
            data=query.encode("utf-8"),
            headers={"Content-Type": "text/xml"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"HTTP {e.code}: {body}")
        result = data["RESPONSE"]["RESULT"][0]
        if "ERROR" in result:
            raise RuntimeError(str(result["ERROR"])[:300])
        return result.get("RoadCondition", [])

    try:
        # Counties is not a queryable attribute; fetch all, filter locally.
        all_rows = ask("")
        rows = [r for r in all_rows
                if set(r.get("Counties") or []) & {24, 25}]
        print(f"RoadCondition rows total={len(all_rows)} "
              f"county24/25={len(rows)}", file=sys.stderr)
        for r in rows:
            rn = str(r.get("RoadNumber") or "")
            if any(x in rn for x in ("94", "45", "12", "356", "1067", "1088")):
                print(f"  sample rn={rn!r} loc={r.get('LocationText')!r} "
                      f"cond={r.get('ConditionText')!r}", file=sys.stderr)
    except Exception as e:
        print(f"RoadCondition failed: {e}", file=sys.stderr)
        return None
    out = []
    for label, road, places in ROAD_SEGMENTS:
        hits = []
        seen = set()
        for r in rows:
            rn = (r.get("RoadNumber") or "").replace(" ", "").upper()
            rn = rn[3:] if rn.startswith("VÄG") else rn
            if rn != road:
                continue
            loc = r.get("LocationText") or ""
            if not any(p in loc for p in places):
                continue
            cond = r.get("ConditionText") or ""
            info = ", ".join(r.get("ConditionInfo") or [])
            sig = (loc, cond, info)
            if sig in seen:
                continue
            seen.add(sig)
            hits.append((loc, cond, info, r.get("ModifiedTime") or ""))
        out.append((label, road, hits))
    return out


def main():
    station = fetch_json(WC_URL, WC_HEADERS)
    if "temp" not in station or "epoch" not in station:
        raise RuntimeError(f"Unexpected station payload: {station}")
    snow = get_snow()
    yr, cloud_tonight, snow_incoming, yr_hourly = get_yr()
    hist = save_history(load_history(), station, yr_hourly)
    aurora = get_aurora(cloud_tonight)
    stats = get_stats()
    avalanche = get_avalanche()
    roads = get_roads()
    cams = fetch_cam_frames()
    now = datetime.now(TZ)
    html = build_html(station, snow, yr, now, hist=hist, aurora=aurora,
                      stats=stats, snow_incoming=snow_incoming, avalanche=avalanche,
                      cams=cams, roads=roads)
    HTML_OUT.parent.mkdir(parents=True, exist_ok=True)
    HTML_OUT.write_text(html, encoding="utf-8")
    obs = datetime.fromtimestamp(station["epoch"], tz=timezone.utc).astimezone(TZ)
    print(json.dumps({
        "temp": station.get("temp"),
        "observed_local": obs.isoformat(),
        "snow_cm": snow[0] if snow else None,
        "yr_rows": len(yr) if yr else 0,
        "history_points": len(hist),
        "aurora": aurora,
        "avalanche": avalanche,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
