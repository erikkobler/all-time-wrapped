<img src="src/all_time_wrapped/assets/icon.png" alt="" width="96" align="right">

# super-wrapped <sub>by erk</sub>

*Connect your Spotify and get a guided analysis of your all-time favourites on Spotify.*

(The repository, the Python package and the command are called `all-time-wrapped`.)

**Contents:** [1. What it is](#1-what-it-is) · [2. How to run it](#2-how-to-run-it) · [3. The concept](#3-the-concept)

---

## 1. What it is

Every December, Spotify gives you a *Wrapped* playlist with your most-played songs of the
year. After a few years you have a whole series of them – but no answer to the obvious
question: **what are my favourite songs and artists of all time?**

**super-wrapped** collects all your Wrapped playlists (2016 → today) and turns them into
one all-time ranking of songs and artists. You decide what "all-time favourite" means to you
by placing a point on a small 2D field and moving one slider – do recent years matter more than
old ones? only the very top songs of each year, or the broad picture? artists with one or two big
hits, or artists who deliver again and again? You see how your favourites developed over the years, and once you
are happy with the result, your **top 100 songs are put into a private playlist** with a name of
your choice (and the erk logo as its picture) on your Spotify account.

It runs on your own computer as a small web app that guides you through the process (there is
also a command-line version). Your listening data stays on your computer.

### An example of AI-assisted software development

This project is also an experiment in a division of labour between a human and an AI:

* **The AI built the software.** The code – the Python package, the web app, the automation of
  the Spotify web player, the tests and this documentation – was written by Claude
  (Anthropic's AI model) in a conversation, from requirements and feedback.
* **The human controlled the concepts.** What is measured, and how, was decided by the human
  author: the scoring model, the formulas and their parameters, the parameter ranges, the
  questions that translate a personal taste into those parameters, and the checking of the
  results. The model was first developed and validated in a spreadsheet; the code is tested
  against that spreadsheet and gives the same score for every song and artist.


---

## 2. How to run it

### Install and start (one line)

**Mac** – open the app *Terminal* (⌘ + Space, type "Terminal"), paste this line and press Enter:

```bash
curl -LsSf https://raw.githubusercontent.com/erikkobler/all-time-wrapped/main/install.sh | sh
```

**Windows** – open *PowerShell* (Start menu, type "PowerShell"), paste this line and press Enter:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/erikkobler/all-time-wrapped/main/install.ps1 | iex"
```

The installer needs no administrator rights and no Python on your computer. It

1. installs [uv](https://docs.astral.sh/uv/), a small tool that brings its own Python,
2. installs all-time-wrapped with it,
3. prepares a browser for the Spotify login – your Google Chrome or Microsoft Edge if you have
   one (with a separate, temporary profile; your own browser profile is not touched), otherwise
   it downloads a Chromium once,
4. puts a **super-wrapped** shortcut (with icon) on your desktop, and
5. starts the app in your browser.

**Next time:** double-click **super-wrapped** on your desktop. A small window opens and the
app appears in your browser; keep that window open while you use the app, close it to stop.
**Update:** run the same line again. **Uninstall:** `uv tool uninstall all-time-wrapped`, delete
the super-wrapped shortcut on the desktop, and delete the folder `.all-time-wrapped` in your home
folder (your data).

### Using the app

1. **Your Wrappeds from Spotify.** A separate browser window opens on Spotify's own login page;
   you sign in there (the app never sees your password). The app finds your Wrapped playlists,
   you check the list – and can paste links for years it missed. When you click *Read*, you are
   asked whether you want to share your Wrapped data with the project (see below); then the songs
   are read and stored on your computer.
2. **Your taste.** Drag the point on the **song field** (left–right: older vs. recent years,
   up–down: top songs vs. all songs) and move the **artist slider** (one or two favourite songs vs.
   consistently good songs). The ranking updates right away; you can change it any time.
3. **Results.** Your top songs and artists, how they developed over the years (choose up to 10
   songs and 10 artists), and how often songs appear in several Wrappeds.
4. **Create the playlist.** Enter a name and confirm. If you already have a playlist with that
   name, the app asks whether to overwrite it (the old one is deleted; Spotify keeps deleted
   playlists restorable for 90 days). The new private playlist gets your top 100 songs and the
   erk logo as its picture, and the app signs out of Spotify.


### Sharing your data with the project (optional)

Each time you read your Wrapped playlists, super-wrapped asks whether you want to share them with
the project for further analyses. Sharing is voluntary – the app works exactly the same without it.

* **If you agree,** each playlist is sent right after it has been read: the rank, title, artists,
  album and Spotify track ID of every song, a random ID created on your computer and the date of
  your consent. When you later create a playlist, the weights and formulas you chose are sent as
  well (with date and time). Everything is pseudonymised: stored only under the random ID, never
  with your name, e-mail address or Spotify account. The data is used only for the author's
  research projects.
* The data is stored in a non-public database in the EU (Supabase, Frankfurt), only the project
  owner can see it, and results are only published in summarised form.
* **Withdraw at any time** with *Withdraw and delete my shared data* in the app (or
  `all-time-wrapped withdraw`): everything sent under your random ID is deleted.

How the database is set up: [docs/sharing-setup.md](docs/sharing-setup.md) and
[`supabase/setup.sql`](supabase/setup.sql).

### Good to know

* **Work or university computers** sometimes block programs started from your user folder
  (e.g. "Access denied"). Then run the commands through Python instead, e.g.
  `python -m all_time_wrapped.cli web`, and set `ATW_BROWSER_CHANNEL=msedge` to use Edge.
* **Privacy.** Spotify password: typed only into Spotify's own page. Listening data: stored in
  `~/.all-time-wrapped/data.sqlite3`; it only leaves your computer if you agree to share it (see above).
* **Why a browser and not the Spotify API?** Spotify's Web API no longer returns Spotify-owned
  playlists such as Wrapped to developer apps, and developer apps are limited to five
  allow-listed users. Working through the normal web player needs no developer app and works for
  anyone. The trade-off: when Spotify changes its web player, a step may break. Failed steps
  save a screenshot in `~/.all-time-wrapped/debug/`, and you can always download the plain list
  of song links. Automating the web player is not covered by Spotify's terms of use – use it for
  your own account and at your own risk.

### For developers

```bash
git clone https://github.com/erikkobler/all-time-wrapped.git
cd all-time-wrapped
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest                                                    # incl. an end-to-end run against a simulated web player
ATW_EXCEL_FIXTURE=path/to/spotify_wrappeds.xlsx pytest   # also cross-check against the original workbook
```

| Command | |
|---|---|
| `all-time-wrapped web` | start the web app |
| `all-time-wrapped` | the same process as an interactive command-line script with an HTML report |
| `all-time-wrapped import-excel FILE` | import data from the original Excel workbook (no Spotify needed) |
| `all-time-wrapped export` | stored songs as CSV |
| `all-time-wrapped withdraw` | withdraw consent and delete the data you shared |
| `all-time-wrapped setup-browser` / `shortcut` | prepare the browser / create the desktop shortcut |

| Variable | Default | |
|---|---|---|
| `ATW_DATA_DIR` | `~/.all-time-wrapped` | data, reports, debug screenshots |
| `ATW_BROWSER_CHANNEL` | Chrome → Edge → own Chromium | force a browser, e.g. `msedge` |
| `ATW_PLAYLIST_NAME` | `all-time-wrapped` | suggested name of the created playlist |
| `ATW_PORT` | `8765` | web app port |
| `ATW_SHARE_URL` / `ATW_SHARE_KEY` / `ATW_SHARE_CONTACT` | see `config.py` | project database for sharing (sharing is off while one is empty) |

---

## 3. The concept

### Data

For every year $y$ there is one Wrapped playlist with about 100 songs. Song $s$ either appears in
year $y$ at rank $r_{s,y}$ (1 = most played), or it does not. Songs are identified by title and
artists. Songs that Spotify no longer offers keep their rank position but are not scored.

### Song score: weighting the top and weighting time

**Step 1 – yearly score (top-weighting).** In every year a song appears, it earns

$$S_{s,y} = (b - r_{s,y})^{\,p}, \qquad b = 101$$

so rank 1 earns $100^p$ and rank 100 earns $1$. The exponent $p$ sets how much the top of a
year matters: with $p = 1$ the points fall linearly with the rank, with larger $p$ the top songs
pull away from the rest.

**Step 2 – aggregation over the years (time-weighting).** Going through the years in order,

$$K_{s,y} = d \cdot K_{s,y-1} + S_{s,y}, \qquad K_{s,\text{before first year}} = 0$$

and the all-time score is the value in the last year $Y$. Written out, a year that lies $Y - y$
years back counts with the weight $d^{\,Y-y}$:

$$\text{score}_s = \sum_y d^{\,Y-y}\, S_{s,y}$$

With $d = 1$ all years count the same; with $d < 1$ older years fade and recent years define
the ranking; with $d > 1$ older years count more.

### Artist score: weighting appearances and weighting time

**Step 1 – yearly score (appearance-weighting).** In year $y$, artist $a$ has
$n_{a,y}$ songs in the Wrapped (a song with several artists counts for each of them), which
together earned $T_{a,y} = \sum_{s \in a} S_{s,y}$ points. The artist's yearly score is

$$I_{a,y} = T_{a,y} \cdot n_{a,y}^{\,q}$$

With $q = 0$ this is simply the sum of the song scores. With $q > 0$, artists with several songs
in the same year get an extra boost – "artists who repeatedly deliver good songs" rise compared to
artists with one or two big favourites.

**Step 2 – aggregation over the years (time-weighting)** works exactly as for songs, with the
same factor $d$.

### From your taste to the parameters

In the web app, the song score is set with one 2D field and the artist score with one slider;
both run from −5 to +5 (the terminal version asks the same as three questions). The positions
set $d$, $p$ and $q$ in uniform steps on each side of 0 (0 keeps the neutral middle: plain sum, $p = 1.5$,
$q = 0.5$).

| Control | Ends | sets | −5 | 0 | +5 |
|---|---|---|---|---|---|
| **Song field, left–right** (time) | older years count more ⟷ recent years count more | decay $d$ | 1.9 | 1.0 | 0.1 |
| **Song field, down–up** (top songs) | lower-ranked songs count as well ⟷ top songs of each year count much more | rank exponent $p$ | 1.0 | 1.5 | 3.0 |
| **Artist slider** | one or two absolute favourite songs ⟷ consistently good songs | artist exponent $q$ | 0.0 | 0.5 | 1.5 |

The song field only changes the song ranking (and, through $d$ and the song scores, the artists);
the artist slider only changes the artist ranking. The default position (time +0.56, top 0,
artist 0) gives $d = 0.9$, $p = 1.5$ and $q = 0.5$.

### Alternative formulas

Both steps are exchangeable. Each formula is a small function in a registry in
[`scoring.py`](src/all_time_wrapped/scoring.py) – adding a variant means adding one entry – and
in the web app they can be switched under "Formulas and numbers (advanced)".

| | Formula | |
|---|---|---|
| song yearly score 1 | $S = b - r$ | linear |
| song yearly score 2 | $S = 1$ | only the appearance counts |
| song yearly score 3 | $S = 100 / r^{p}$ | top ranks count disproportionately |
| **song yearly score 4** (default) | $S = (b - r)^{p}$ | as above |
| artist yearly score 1 | $I = T$ | sum of the song scores |
| **artist yearly score 2** (default) | $I = T \cdot n^{q}$ | as above |
| artist yearly score 3 | $I = (T / n) \cdot n^{q}$ | average × number of songs$^q$ |
| aggregation 1 | $K_y = K_{y-1} + S_y$ | plain sum |
| **aggregation 2** (default) | $K_y = d \cdot K_{y-1} + S_y$ | as above |
| aggregation 3 | $K_y = \max(K_{y-1}, S_y)$ | best single year |

### A side analysis: how often do songs come back?

For every song, the app counts in how many Wrappeds it appears ($k = 1, 2, \dots$) and compares
this distribution with a Poisson distribution. Songs with $k = 0$ are never observed, so the fair
comparison is a *zero-truncated* Poisson whose $\lambda$ is chosen to reproduce the observed mean.
In the author's data the observed distribution has both more one-time songs and more long-lasting
favourites than that model predicts – it is over-dispersed, as expected when songs differ strongly
in how "sticky" they are.

---

## License

MIT
