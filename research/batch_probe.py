"""Read contradictory postconditions on matching commits of a live screen, no input."""

import argparse
import asyncio
from pathlib import Path

from .live_quiet import QuietTrial

PAIRS = [
    (
        "The empty location or restaurant field is focused.",
        "The location or restaurant field is not focused.",
    ),
    (
        "The location or restaurant field displays Kyoto.",
        "The location or restaurant field is empty.",
    ),
    (
        "The location or restaurant field is empty.",
        "The location or restaurant field displays Osaka.",
    ),
]


class ProbeTrial(QuietTrial):
    async def measure(self):
        await self.wait_for(lambda: self.latest and self.latest.pts_ms >= 2000)
        self.stage = "diagnostic"
        for index, pair in enumerate(PAIRS):
            questions = [
                "Inspect only the latest visible screen. Is this condition visibly true now "
                f"for Location or restaurant? {claim} "
                "Answer only YES if directly visible, NO if contradicted, UNKNOWN otherwise."
                for claim in pair
            ]
            minimum = self.latest.frame
            answers = await asyncio.gather(
                *(
                    self.model.query(q, minimum_frame=minimum, timeout=3, limit=12)
                    for q in questions
                )
            )
            self.record(
                "pair",
                index=index,
                questions=questions,
                answers=answers,
                minimum=minimum,
                same_commit=answers[0]["commit"] == answers[1]["commit"],
            )
            print(index, [(a["commit"], a["text"]) for a in answers], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--window", type=int, required=True)
    p.add_argument("--region", type=int, nargs=4, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(arm="efficient", city="restaurant_field")
    asyncio.run(ProbeTrial(p.parse_args()).run_quiet())
