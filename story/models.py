from django.conf import settings
from django.db import models


class StoryProgress(models.Model):
    """A story mission a player has won, with their best result."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="story_progress")
    mission = models.CharField(max_length=8)     # an id of engine.story, e.g. "c1m1"
    stars = models.PositiveSmallIntegerField()
    best_ms = models.PositiveIntegerField()      # game time
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["mission"]
        constraints = [models.UniqueConstraint(fields=["user", "mission"], name="story_one_result_per_mission")]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.mission}"
