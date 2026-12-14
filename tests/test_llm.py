from types import SimpleNamespace

from all_time_wrapped.llm import ClaudeHelper, heuristic_pick

CANDIDATES = {
    2016: [
        {"id": "5Zzzzzzzzzzzzzzzzzzzz1", "text": "Your Top Songs 2016\nBy someuser", "position": 0},
        {"id": "37i9dQZF1CyLMmUyAqmIBU", "text": "Your Top Songs 2016\nSpotify", "position": 1},
    ],
    2017: [{"id": "37i9dQZF1DXglobal2017a", "text": "Top Songs 2017 - Global\nSpotify", "position": 0}],
}


class _FakeMessages:
    def __init__(self, text):
        self.text = text
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(text=self.text)])


def _helper(text):
    h = ClaudeHelper.__new__(ClaudeHelper)
    h.model = "test-model"
    h.client = SimpleNamespace(messages=_FakeMessages(text))
    return h


def test_claude_pick_parses_json_and_rejects_unknown_ids():
    h = _helper('Sure!\n{"picks": {"2016": "37i9dQZF1CyLMmUyAqmIBU", "2017": "made-up-id"}, "reasons": {"2016": "Spotify-owned"}}')
    picks = h.pick_wrapped(CANDIDATES)
    assert picks == {2016: {"id": "37i9dQZF1CyLMmUyAqmIBU", "reason": "Spotify-owned", "by": "claude"}}
    sent = h.client.messages.calls[0]
    assert "37i9dQZF1CyLMmUyAqmIBU" in sent["messages"][0]["content"]


def test_claude_garbage_answer_gives_no_picks():
    assert _helper("I cannot help with that").pick_wrapped(CANDIDATES) == {}


def test_rules_pick_spotify_owned_and_skip_charts():
    picks = heuristic_pick(CANDIDATES)
    assert picks[2016]["id"] == "37i9dQZF1CyLMmUyAqmIBU"
    assert 2017 not in picks
