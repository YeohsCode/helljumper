"""Private local screenshots and real decision evidence for desktop sessions."""

import json
from collections import deque


class Review:
    """Optional, local-only evidence for individual OSWorld decisions."""

    def __init__(self, folder):
        folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        (folder / ".gitignore").write_text("*\n")
        self.folder = folder
        self.frames = deque(maxlen=20)

    def capture(self, frame, payload):
        self.frames.append((frame.frame, frame.pts_ms, payload))

    def prepare(self, call, snapshot, observations):
        stem = f"{call:03}"
        (self.folder / f"{stem}.png").write_bytes(snapshot.png)
        sources = []
        for index, obs in enumerate(observations):
            source = dict(obs)
            for number, ms, data in reversed(self.frames):
                if ms == obs["ms"]:
                    name = f"{stem}-source-{index}.png"
                    (self.folder / name).write_bytes(data)
                    source.update(frame=number, image=name)
                    break
            sources.append(source)
        self.pending = {
            "frame": snapshot.number,
            "ms": snapshot.ms,
            "observations": sources,
        }

    def finish(self, call, reply, current):
        stem = f"{call:03}"
        row = dict(
            self.pending,
            action=reply.action,
            decision={
                "action": reply.action,
                "args": reply.args,
                "evidence": reply.evidence,
            },
            evidence=reply.evidence,
            reply_frame=current.number,
            reply_ms=current.ms,
        )
        if current.number != self.pending["frame"]:
            (self.folder / f"{stem}-reply.png").write_bytes(current.png)
        if reply.action == "CLICK":
            args = reply.args.split()
            if len(args) == 2 and all(
                a.isascii() and a.isdigit() and len(a) <= 4 and int(a) <= 1000
                for a in args
            ):
                row["point_1000"] = list(map(int, args))
        (self.folder / f"{stem}.json").write_text(json.dumps(row, ensure_ascii=False))
