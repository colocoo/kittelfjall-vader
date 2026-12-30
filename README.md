# Kittelfjäll väder – Borkalia

Vädersida för stugan i Borkalia, Kittelfjäll. Stationsvärden från WeatherCloud
(station IKITTE5), snödjup från SMHI, prognos från YR (MET Norway),
norrskensbedömning från NOAA Kp-prognos.

Sidan byggs och publiceras automatiskt var 10:e minut med GitHub Actions
(`.github/workflows/update.yml` kör `update.py`). Historiken sparas i
`history.json` och committas tillbaka till repot vid varje körning.

Endast offentlig väderdata. Inga API-nycklar.
