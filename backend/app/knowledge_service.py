import re
from pathlib import Path
from typing import Optional

from .kb_storage import KnowledgeBaseStorage, LocalKnowledgeBaseStorage
from .models import SourceReference, StoryEntry


STOPWORDS = {
    "the", "is", "are", "was", "were", "what", "why", "who", "when", "where",
    "how", "did", "do", "does", "about", "over", "between", "for", "and",
    "in", "on", "at", "of", "to", "a", "an", "it", "this", "that", "there",
    "anything", "with", "from", "tell", "me", "please",
}


def _tokenize(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
    return {t for t in tokens if len(t) > 1 and t not in STOPWORDS}


class KnowledgeBaseService:
    """Loads and queries separated local JSON knowledge files.

    Structured to scale across all 16 tournament teams and multiple matches
    without modifying API routes or UI components.
    """

    def __init__(
        self,
        kb_dir: Path,
        storage: Optional[KnowledgeBaseStorage] = None,
    ) -> None:
        self.kb_dir = kb_dir
        self.storage: KnowledgeBaseStorage = storage or LocalKnowledgeBaseStorage(kb_dir)
        self._load()

    def reload(self) -> None:
        self._load()

    def _load_json(self, filename: str) -> dict:
        return self.storage.read_doc(filename)

    def _load(self) -> None:
        self.tournaments_data = self._load_json("tournaments.json")
        self.teams_data = self._load_json("teams.json")
        self.matches_data = self._load_json("matches.json")
        self.stories_data = self._load_json("stories.json")

        self.tournaments = self.tournaments_data.get("tournaments", [])
        self.teams = self.teams_data.get("teams", [])
        self.matches = self.matches_data.get("matches", [])
        self.stories = self.stories_data.get("stories", [])
        self.suggested_questions = self.stories_data.get("suggested_questions", [])

    def get_summary_counts(self) -> dict[str, int]:
        tournament = self.tournaments[0] if self.tournaments else {}
        return {
            "tournament_capacity": int(tournament.get("max_teams", 16)),
            "loaded_teams": len(self.teams),
            "loaded_matches": len(self.matches),
            "loaded_stories": len(self.stories),
        }

    def get_stories(
        self,
        match_id: Optional[str] = None,
        team_id: Optional[str] = None,
        classification: Optional[str] = None,
    ) -> list[StoryEntry]:
        team_name_filter = None
        if team_id:
            for team in self.teams:
                if team.get("team_id") == team_id:
                    team_name_filter = team.get("name", "").lower()
                    break

        results: list[StoryEntry] = []
        for item in self.stories:
            if match_id and item.get("match_id") != match_id:
                continue
            if classification and item.get("claim_type") != classification:
                continue
            if team_name_filter:
                item_teams = [t.lower() for t in item.get("teams", [])]
                if team_name_filter not in item_teams:
                    continue
            results.append(StoryEntry(**item))
        return results

    def get_match_context(self, match_id: Optional[str]) -> Optional[dict]:
        if not match_id:
            return self.matches[0] if self.matches else None
        for match in self.matches:
            if match.get("match_id") == match_id:
                return match
        return None

    def get_match_stories_context(
        self,
        match_id: Optional[str] = None,
        team_id: Optional[str] = None,
    ) -> list[dict]:
        """Returns all curated stories for a match (plus team metadata) to support full narrative synthesis."""
        candidates = self.stories
        if match_id:
            candidates = [s for s in candidates if s.get("match_id") == match_id]

        if team_id:
            team_obj = next((t for t in self.teams if t.get("team_id") == team_id), None)
            if team_obj:
                t_name = team_obj.get("name", "").lower()
                candidates = [
                    s for s in candidates
                    if t_name in [tm.lower() for tm in s.get("teams", [])]
                ]
        return candidates

    def retrieve_relevant_stories(
        self,
        question: str,
        match_id: Optional[str] = None,
        team_id: Optional[str] = None,
        limit: int = 4,
    ) -> list[tuple[int, dict]]:
        """Scores and retrieves relevant story entries from the knowledge base."""
        q_lower = question.lower().strip()
        q_tokens = _tokenize(q_lower)

        candidates = self.stories
        if match_id:
            candidates = [s for s in candidates if s.get("match_id") == match_id]

        if team_id:
            team_obj = next((t for t in self.teams if t.get("team_id") == team_id), None)
            if team_obj:
                t_name = team_obj.get("name", "").lower()
                candidates = [
                    s for s in candidates
                    if t_name in [tm.lower() for tm in s.get("teams", [])]
                ]

        scored: list[tuple[int, dict]] = []
        for story in candidates:
            score = 0
            keywords = story.get("keywords", [])
            for kw in keywords:
                kw_lower = kw.lower()
                if kw_lower in q_lower:
                    score += 4 if " " in kw_lower else 2

            haystack = " ".join(
                [
                    story.get("title", ""),
                    story.get("summary", ""),
                    story.get("details", ""),
                    " ".join(story.get("teams", [])),
                ]
            )
            h_tokens = _tokenize(haystack)
            overlap = q_tokens.intersection(h_tokens)
            score += len(overlap)

            if score > 0:
                scored.append((score, story))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[:limit]

    @staticmethod
    def to_source_reference(story: dict) -> SourceReference:
        src = story.get("source", {})
        return SourceReference(
            story_id=story["story_id"],
            title=src.get("title", story["title"]),
            origin=src.get("origin", "RivalIQ Knowledge Base"),
            claim_type=story["claim_type"],
            status_label=story["status_label"],
        )
