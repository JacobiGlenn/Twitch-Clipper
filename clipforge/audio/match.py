"""Pick a track from YAML mood, energy, tempo, and tag rules."""

from __future__ import annotations

from clipforge.audio.manifest import TrackRecord
from clipforge.audio.settings import CategoryRule, GameMatch, MusicSettings


def choose_track(
    tracks: list[TrackRecord],
    settings: MusicSettings,
    *,
    game: str,
    category: str,
    hook: str = "",
) -> TrackRecord | None:
    """Highest scoring local track for this game and clip category."""
    if not tracks:
        return None
    rules = settings.matching.for_game(game or "default")
    rule = _rule_for(rules, category, hook)
    ranked = sorted(tracks, key=lambda track: (_score(track, rules, rule), track.id), reverse=True)
    best = ranked[0]
    if _score(best, rules, rule) <= 0 and rules.moods:
        return None
    return best


def _rule_for(rules: GameMatch, category: str, hook: str) -> CategoryRule:
    text = f"{category} {hook}".lower()
    if "ace" in text and "ace" in rules.categories:
        return rules.categories["ace"]
    return rules.categories.get(category) or CategoryRule()


def _score(track: TrackRecord, rules: GameMatch, rule: CategoryRule) -> float:
    tags = {tag.lower() for tag in track.tags}
    score = 0.0
    if rules.moods:
        mood_hits = sum(1 for mood in rules.moods if mood.lower() in tags)
        if mood_hits == 0:
            return 0.0
        score += mood_hits
    if rule.tags:
        score += sum(1.5 for tag in rule.tags if tag.lower() in tags)
    if len(rule.energy) == 2:
        low, high = rule.energy
        if low <= track.energy <= high:
            score += 2
        else:
            score -= 1
    if len(rule.bpm) == 2 and track.bpm > 0:
        low, high = rule.bpm
        if low <= track.bpm <= high:
            score += 2
        else:
            score -= 1
    return score
