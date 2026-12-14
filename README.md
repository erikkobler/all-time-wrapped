# all-time-wrapped

*Connect your Spotify and an LLM, and get a guided analysis of your all-time favourites on Spotify.*

Spotify gives you one *Wrapped* playlist per year. **all-time-wrapped** collects all of them
(2016 → today), turns them into an all-time ranking of your songs and artists, shows how
your favourites developed over the years, and – after you approve the result – puts your
**top 100 songs into a private playlist called `all-time-wrapped`** on your Spotify account.

It comes in two forms that do the same thing:

* a **web app** (GUI) that guides you through the process, and
* an interactive **command-line script**.

Everything runs locally on your computer. Your listening data is stored on your computer
only.

---

## Installation

Requires Python 3.10+.

```bash
git clone https://github.com/erikkobler/all-time-wrapped.git
cd all-time-wrapped
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
playwright install chromium         # the browser used for Spotify
```

**Windows (PowerShell):** same steps, with `py -m venv .venv` and `.venv\Scripts\Activate.ps1`.
If PowerShell refuses to run the activation script, run once
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Run it natively in Windows, not inside WSL
(the Spotify login needs a visible browser window). Keep the folder outside OneDrive so the
`.venv` is not synced. Instead of downloading Chromium you can use the built-in Edge:
`$env:ATW_BROWSER_CHANNEL="msedge"`.

You also need an **Anthropic API key** (https://console.anthropic.com) for the step in which
Claude identifies your Wrapped playlists. It is optional – without it, simple rules are used.

## Usage

### Web app

```bash
all-time-wrapped web
```

Opens http://127.0.0.1:8765 and walks you through five steps:

1. **Connect Claude** – paste your API key (kept in memory only, never saved).
2. **Your Wrappeds from Spotify** – a separate browser window opens on Spotify's own login
   page; you sign in there. The app searches for your Wrapped playlists, Claude picks the
   right one per year, you check the list (and can paste links for missing years), and the
   songs are read and **stored permanently**.
3. **Your taste** – three questions on a −5 … +5 scale (editable at any time).
4. **Results** – top songs, top artists, yearly and cumulative score plots for up to 10 songs
   and 10 artists of your choice, and the frequency distribution with Poisson fits.
5. **Create the playlist** – after you confirm, the private playlist is created and the app
   signs out of Spotify.

### Command-line script

```bash
all-time-wrapped            # or: all-time-wrapped run --profile me
```

Same process in the terminal. Results open as an HTML report with all tables and plots; you
can adjust the answers and look again as often as you like before confirming.

### Other commands

```bash
all-time-wrapped import-excel spotify_wrappeds.xlsx --profile me   # use existing data, no Spotify needed
all-time-wrapped export --profile me                               # stored songs as CSV
```

## How it works

```
Spotify web player ──(Playwright, you sign in)──► search "Your Top Songs 2019", …
                                                   │
                         Claude picks the personal Wrapped playlist per year (fuzzy part)
                                                   │
                       fixed scraper reads every playlist row by row ──► SQLite (local)
                                                   │
                     scoring (yearly score → aggregation over years) ──► tables, plots
                                                   │
                 you confirm ──► private playlist "all-time-wrapped" ──► sign out
```

**Why a browser and not the Spotify API?** Spotify's Web API no longer returns
Spotify-owned playlists (which Wrapped playlists are) to developer apps, and since
February 2026 developer apps need a Premium owner and are limited to five allow-listed users.
Working through the normal web player needs no developer app and works for anyone.
The trade-off: Spotify can change its web player, which may break a step. Failed steps save a
screenshot in `~/.all-time-wrapped/debug/`, and you can always download the plain list of
song links and paste them into a playlist in the Spotify desktop app.

## The scores

All formulas are small functions in registries in
[`scoring.py`](src/all_time_wrapped/scoring.py); adding a variant means adding one entry.
The defaults are the formulas selected in the original Excel workbook.

**Songs.** For each year, a song that is in that year's Wrapped at rank *r* gets a yearly score
*S*, and the years are then aggregated in order into a cumulative score *K*:

| | Formula | |
|---|---|---|
| yearly score 1 | S = base − r | rank 1 = 100 … rank 100 = 1 |
| yearly score 2 | S = 1 | only the appearance counts |
| yearly score 3 | S = 100 / r^p | top ranks count disproportionately |
| **yearly score 4** (default) | **S = (base − r)^p** | like 1, high ranks weighted more |
| aggregation 1 | K = K_prev + S | sum |
| **aggregation 2** (default) | **K = K_prev · d + S** | d < 1: older years fade |
| aggregation 3 | K = max(K_prev, S) | best single year |

**Artists.** Per year, *T* = sum of the yearly scores of the artist's songs (a song with
several artists counts for each of them), *n* = number of the artist's songs in that year:

| | Formula | |
|---|---|---|
| yearly score 1 | I = T | sum |
| **yearly score 2** (default) | **I = T · n^q** | sum, weighted by number of songs |
| yearly score 3 | I = (T / n) · n^q | average × number^q |

followed by the same aggregations as for songs (default: decay with *d*).

### The three questions

Answers are on an 11-point scale from −5 to +5. They set the numbers *d*, *p* and *q*; the
formulas stay as chosen.

| Question | sets | −5 | 0 | +5 | steps |
|---|---|---|---|---|---|
| 1. Do older or newer Wrappeds define your taste more accurately? | decay *d* (songs and artists) | 1.75 (older count more) | 1.0 (plain sum) | 0.75 (newer count more) | 0.15 per step below 0, 0.05 above |
| 2. Are your yearly top favourites much more important than lower-ranked songs? | rank exponent *p* | 1.0 | 1.5 | 2.0 | 0.1 |
| 3. Are top artists defined by top-top songs or by spread over many songs? | artist exponent *q* | 0.0 (plain sum) | 0.5 | 1.0 | 0.1 |

Default answers are **+2, 0, 0**, which give the standard numbers d = 0.9, p = 1.5 and q = 0.5. In the web app,
the formulas and all numbers can also be changed directly ("advanced").

## Privacy

* **Spotify password:** typed by you into Spotify's own login page in a separate browser
  window. The program never sees it. The browser profile is temporary; the app signs out of
  Spotify after creating the playlist, after 30 idle minutes, or when you click "Sign out".
* **Anthropic API key:** kept in memory while the program runs, never written to disk.
  Only the search results for "Your Top Songs <year>" (playlist ids, titles, subtitles) are sent to Claude – no listening data.
* **Listening data:** stored in `~/.all-time-wrapped/data.sqlite3` (change with
  `ATW_DATA_DIR`). Nothing is uploaded anywhere.
* Automating the Spotify web player is not something Spotify's terms of use allow; use it for
  your own account and at your own risk.

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | used by the script instead of asking |
| `ATW_CLAUDE_MODEL` | `claude-haiku-5-5` | model for finding the playlists |
| `ATW_DATA_DIR` | `~/.all-time-wrapped` | data, reports, debug screenshots |
| `ATW_BROWSER_CHANNEL` | bundled Chromium | e.g. `chrome` to use your installed Chrome |
| `ATW_PLAYLIST_NAME` | `all-time-wrapped` | name of the created playlist |
| `ATW_PORT` | `8765` | web app port |

## Development

```bash
pip install -e ".[dev]"
pytest
ATW_EXCEL_FIXTURE=path/to/spotify_wrappeds.xlsx pytest   # also cross-check against the original workbook
```

## License

MIT
