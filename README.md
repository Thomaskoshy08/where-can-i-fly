# Getawhere website (formerly Where Can I Fly)

Website for the Getawhere app: landing page, 361 free city travel guides, About, Contact, Privacy and Terms.

Live site: https://nordviaapps.com/

## How it's built

The pages are plain HTML made by one script. Don't edit the generated `.html` files by hand; change the source and rebuild:

    python3 tools/build_site.py

- `site.json`: app name, tagline, company name, web address and contact email. **Change the name or move to your own domain here**, then rebuild.
- `src/index.html`: home page body (`{{name}}` becomes the app name).
- `data/guides.json`: city guides, copied from the app. Refresh with `python3 tools/import_guides.py ../project-pace`, then rebuild.
- `app-ads.txt`: says that ads sold by our AdMob account are really ours. It must stay at the root of the domain.
- `style.css`: styles (light and dark mode). `img/`: app screenshots.
- Generated: `index.html`, `about.html`, `contact.html`, `privacy.html`, `terms.html`, `404.html`, `guides/`, `sitemap.xml`, `robots.txt`, and `CNAME` when `site.json` uses your own domain.

## The domain (nordviaapps.com)

- Registered at Cloudflare. DNS: four `A` records for `@` pointing to 185.199.108.153, 185.199.109.153, 185.199.110.153 and 185.199.111.153, and a `CNAME` record for `www` pointing to `thomaskoshy08.github.io`, all with the proxy off ("DNS only"). The `MX` and `TXT` records belong to email; leave them alone.
- GitHub: Settings > Pages > Custom domain is `nordviaapps.com`, with "Enforce HTTPS" on. The site is published by a workflow, so that setting is what counts, not the `CNAME` file.
- `"company"` in `site.json` is the legal company name shown on the pages, and `"companyNumber"` its UEN, shown on the contact page.
- To move again, change `"url"` in `site.json`, the address in `.github/workflows/weather.yml` and `tools/trending.py`, and the app's `lib/data/site.dart`, then rebuild.

## Data and jobs

- `data/fares.json`, `data/currencies.json` and `data/places.json`: today's fares, exchange rates and places, pushed here every day by the app repository's fares job (it needs the `WEBSITE_TOKEN` secret there). The app downloads `fares.json` for fresh prices and price alerts; `tools/weather.py` reads `places.json`.
- `data/app/v1/`: the app's data files (routes, places, visa rules, guides, guide translations, exchange rates, Agoda numbers), which the app downloads so they stay fresh without an app update. Pushed here by the app repository's jobs (`tools/publish_app_data.py` there): visa rules and routes every Monday, exchange rates daily, guides whenever they change. Don't edit them by hand.
- `tools/trending.py` and `.github/workflows/trending.yml`: every Sunday, find the three most-read sights (Wikipedia page views, rising ones first) within 10 km of each city and write `data/app/v1/trending.json` for the app's "Trending there now". City centres are cached in `data/trending_centres.json`. Free, no key.
- `tools/weather.py` and `.github/workflows/weather.yml`: once a day, fetch the 10-day forecast for every place from Apple WeatherKit and publish the site with `data/weather.json` (forecast) and `data/climate.json` (usual weather per month, committed), which the app downloads. This job publishes the site, so Settings > Pages > Source must be "GitHub Actions". It needs the secrets `WEATHERKIT_KEY`, `WEATHERKIT_KEY_ID`, `WEATHERKIT_TEAM_ID` and `WEATHERKIT_SERVICE_ID`.
