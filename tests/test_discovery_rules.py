from all_time_wrapped.spotify.discover import pick_wrapped, search_queries

OWN = "37i9dQZF1CyLMmUyAqmIBU"


def cards(year, *items):
    return {year: [{"id": i, "text": t, "position": p} for p, (i, t) in enumerate(items)]}


def test_english_and_german_names_are_found():
    for year, title in [
        (2019, "Your Top Songs 2019\nSpotify"),
        (2016, "Your Top Songs 2016\nSpotify"),
        (2019, "Deine Top-Songs 2019\nSpotify"),
        (2016, "Deine Top Tracks aus 2016\nSpotify"),
        (2022, "Deine Top Songs 2022\nErstellt für erk"),
    ]:
        assert pick_wrapped(cards(year, (OWN, title)))[year]["id"] == OWN, title


def test_lookalikes_and_charts_are_skipped():
    picks = pick_wrapped(cards(
        2019,
        ("5Zzzzzzzzzzzzzzzzzzzz1", "Your Top Songs 2019\nBy someuser"),   # copy by another user
        ("37i9dQZF1DXglobal2019a", "Top Songs 2019 - Global\nSpotify"),   # Spotify chart
        (OWN, "Your Top Songs 2019\nSpotify"),
    ))
    assert picks[2019]["id"] == OWN
    assert pick_wrapped(cards(2017, ("37i9dQZF1DXglobal2017a", "Top Songs 2017 - Global\nSpotify"))) == {}
    assert pick_wrapped(cards(2017, ("5Zzzzzzzzzzzzzzzzzzzz1", "Your Top Songs 2017\nBy someuser"))) == {}
    assert pick_wrapped(cards(2018, (OWN, "Deine Top-Songs 2019\nSpotify"))) == {}  # wrong year


def test_german_early_years_get_their_own_search():
    assert "Deine Top Tracks aus 2016" in search_queries(2016)
    assert search_queries(2019) == ["Your Top Songs 2019", "Deine Top-Songs 2019"]
