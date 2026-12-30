#!/usr/bin/env python3
"""Fetch Kittelfjäll weather data, generate HTML, publish/update on Litehost.

Idempotent: first run publishes and saves project id/URL in state.json
next to this script; later runs update the same project (same URL).
Only public weather data. No API keys.
"""
import json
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
          "?lat=65.236&lon=15.464")
YR_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KittelfjallVader/1.0; +https://example.org)"}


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

def save_history(hist, station):
    cutoff = station["epoch"] - 8*86400
    hist = [h for h in hist if h.get("epoch",0) >= cutoff]
    if not hist or hist[-1].get("epoch") != station["epoch"]:
        hist.append({
            "epoch": station["epoch"], "temp": station.get("temp"),
            "wspd": station.get("wspd"), "wspdhi": station.get("wspdhi"),
            "hum": station.get("hum"), "bar": station.get("bar"),
            "rain": station.get("rain"),
        })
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
    """snow: (cm, date_str, epoch). Returns (calc_cm, new24_cm or None, note)."""
    if not snow:
        return None
    cm, sdate, sepoch = snow
    # precipitation increments from cumulative daily rain in history
    def precip_between(start_epoch, end_epoch):
        total = 0.0; prev = None; covered = False
        for hrec in hist:
            if hrec["epoch"] < start_epoch:
                prev = hrec; continue
            if hrec["epoch"] > end_epoch: break
            covered = True
            if prev is not None and hrec.get("rain") is not None and prev.get("rain") is not None:
                d = hrec["rain"] - prev["rain"]
                if d < 0: d = hrec["rain"]  # daily counter reset
                temp = hrec.get("temp")
                if temp is not None and temp < 1 and d > 0:
                    factor = 1.0 + min(0.5, max(0.0, -temp/10*0.5)) if temp < 0 else 1.0
                    total += d * factor  # cm of snow
            prev = hrec
        return total, covered
    now_epoch = hist[-1]["epoch"] if hist else sepoch
    added, covered = precip_between(sepoch, now_epoch)
    # small compaction/thaw reduction: 0.5 cm/day since SMHI measurement, max 3 cm
    days = max(0.0, (now_epoch - sepoch)/86400)
    full_cover = hist and hist[0]["epoch"] <= sepoch + 3600
    calc = cm + added - (min(3.0, 0.5*days) if full_cover else 0) if covered else cm
    new24, cov24 = precip_between(now_epoch-86400, now_epoch)
    hist_start = hist[0]["epoch"] if hist else None
    return {
        "calc": max(0.0, calc), "added": added, "covered": covered,
        "new24": new24 if (hist_start and hist_start <= now_epoch-80000) else None,
        "hist_start": hist_start,
        "full": bool(hist and hist[0]["epoch"] <= sepoch + 3600),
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

def build_html(station, snow, yr, now, hist=None, aurora=None, stats=None, snow_incoming=False):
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
            note = ("" if calc.get("full") else
                    "<p class=\"muted\">Beräkningen startar nu och fylls på när stationen mäter nederbörd.</p>")
            calc_html = f"""
      <div class="grid" style="margin-top:10px">
        <div><div class="label">Uppmätt · SMHI {sdate}</div><div class="value">{cm:.0f} cm</div></div>
        <div><div class="label">Beräknat nu</div><div class="value">ca {calc['calc']:.0f} cm</div></div>
      </div>
      {new24}{note}
      <p class="muted">Beräknat värde: SMHI-mätningen plus stationens nederbörd sedan dess som fallit som snö, minus lite packning. Uppskattning, inte mätning.</p>"""
        snow_html = f"""
    <section class="card">
      <h2>Snödjup</h2>
      {calc_html}
      <p class="muted">SMHI station Kittelfjäll D mäter en gång per dygn.</p>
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
        warn_html = f'<section class="card" style="background:#5a3413"><h2 style="color:#f5c98a">Vädervarning</h2>{items}</section>'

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
      <h2>Historik</h2>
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
      <h2>Norrsken i natt</h2>
      <p>Chans: <strong>{aurora['chance']}</strong>. Kp-prognos upp till {fmt(aurora['kp'])}{cloud_txt}. Bästa tid runt {aurora['best']}.</p>
      <p class="muted">Bedömning från NOAA Kp-prognos och YR molnighet. Norrsken syns bäst i mörker utan moln.</p>
    </section>"""
    else:
        aurora_html = """
    <section class="card">
      <h2>Norrsken</h2>
      <p><a href="https://www.swpc.noaa.gov/products/aurora-30-minute-forecast">Se norrskensprognos hos NOAA</a></p>
    </section>"""

    yr_rows = ""
    if yr:
        for row in yr:
            yr_rows += (f"<tr><td>{row['time']}</td><td>{fmt(row['temp'],0)}°</td>"
                        f"<td>{row['symbol']}</td><td>{fmt(row['wind'],0)} m/s</td>"
                        f"<td>{fmt(row['precip'])} mm</td></tr>\n")
        yr_html = f"""
    <section class="card">
      <h2>Prognos från YR</h2>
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
<meta http-equiv="refresh" content="600">
<title>Kittelfjäll väder – Borkalia</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; padding: 16px;
         background: #0e2233; color: #f2f6f9; }}
  main {{ max-width: 560px; margin: 0 auto; }}
  h1 {{ font-size: 1.4rem; margin: 0 0 2px; }}
  .sub {{ color: #a9c0cf; margin: 0 0 16px; }}
  .card {{ background: #17334a; border-radius: 14px; padding: 16px; margin-bottom: 14px; }}
  .card h2 {{ font-size: 1rem; margin: 0 0 8px; color: #a9c0cf; text-transform: uppercase;
              letter-spacing: .05em; }}
  .temp {{ font-size: 5rem; font-weight: 700; line-height: 1; }}
  .big {{ font-size: 2.4rem; font-weight: 700; }}
  .muted {{ color: #a9c0cf; font-size: .9rem; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
  .grid div {{ background: #122b3f; border-radius: 10px; padding: 10px; }}
  .grid .label {{ color: #a9c0cf; font-size: .8rem; text-transform: uppercase; }}
  .grid .value {{ font-size: 1.25rem; font-weight: 600; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .95rem; }}
  th, td {{ text-align: left; padding: 6px 4px; border-bottom: 1px solid #24455e; }}
  th {{ color: #a9c0cf; font-weight: 600; }}
  a {{ color: #7fc4e8; }}
  ul {{ margin: 0; padding-left: 18px; line-height: 1.9; }}
  footer {{ color: #a9c0cf; font-size: .85rem; text-align: center; margin: 18px 0 6px; }}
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
      <div><div class="label">Vind</div><div class="value">{wind_txt}</div></div>
      <div><div class="label">Luftfuktighet</div><div class="value">{fmt(station.get('hum'),0)} %</div></div>
      <div><div class="label">Daggpunkt</div><div class="value">{fmt(station.get('dew'))}°</div></div>
      <div><div class="label">Lufttryck</div><div class="value">{fmt(station.get('bar'),0)} hPa</div></div>
      <div><div class="label">Nederbörd i dag</div><div class="value">{fmt(station.get('rain'))} mm</div></div>
    </div>
  </section>
{warn_html}
{snow_html}
{hist_html}
{aurora_html}
{yr_html}
  <section class="card">
    <h2>Lavinprognos</h2>
    <p>Södra Lapplandsfjällen (Kittelfjäll, Saxnäs, Borgafjäll) bedöms dagligen under säsong.</p>
    <p><a href="https://www.lavinprognoser.se/">Se aktuell lavinprognos på lavinprognoser.se</a></p>
  </section>

  <section class="card">
    <h2>Webbkameror</h2>
    <p class="muted">Livebilder hos kittelfjall.com.</p>
    <ul>
      <li><a href="https://kittelfjall.com/webbkamera/borkan">Borkan</a></li>
      <li><a href="https://kittelfjall.com/webbkamera/jan-express">Jan Express</a></li>
      <li><a href="https://kittelfjall.com/webbkamera/hotelliften">Hotelliften</a></li>
    </ul>
  </section>

  <section class="card">
    <h2>Stationen</h2>
    <p><a href="https://app.weathercloud.net/home#8649194576">Se stationen hos WeatherCloud</a></p>
  </section>

  <footer>
    Sidan uppdateras automatiskt ungefär var 10:e minut.<br>
    Senast uppdaterad kl. {updated_str}. Stationsvärden från WeatherCloud,
    snödjup från SMHI, prognos från YR (MET Norway).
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
        now = datetime.now(timezone.utc)
        for ts in d["properties"]["timeseries"]:
            t = datetime.fromisoformat(ts["time"].replace("Z", "+00:00"))
            if t < now:
                continue
            det = ts["data"]["instant"]["details"]
            nxt = ts["data"].get("next_1_hours") or ts["data"].get("next_6_hours") or {}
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
        return picked, cloud_tonight, snow_incoming
    except Exception as e:
        print(f"YR failed: {e}", file=sys.stderr)
        return None, None, False



def main():
    station = fetch_json(WC_URL, WC_HEADERS)
    if "temp" not in station or "epoch" not in station:
        raise RuntimeError(f"Unexpected station payload: {station}")
    snow = get_snow()
    yr, cloud_tonight, snow_incoming = get_yr()
    hist = save_history(load_history(), station)
    aurora = get_aurora(cloud_tonight)
    stats = get_stats()
    now = datetime.now(TZ)
    html = build_html(station, snow, yr, now, hist=hist, aurora=aurora,
                      stats=stats, snow_incoming=snow_incoming)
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
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
