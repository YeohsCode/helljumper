from PIL import ImageChops


class Mock:
    """Detect frame changes on a 160 by 90 luminance preview."""

    def reset(self):
        self.previous = None

    def update(self, chunk, command, stop):
        changed = []
        first = self.previous is None
        for frame in chunk.frames:
            preview = frame.pixels.convert("L").resize((160, 90))
            if self.previous is not None:
                diff = ImageChops.difference(preview, self.previous).histogram()
                if sum(diff[24:]) >= 32:
                    changed.append(frame.frame)
            self.previous = preview
        kind = "changed" if changed else "initial" if first else "Silence"
        return (
            kind,
            None,
            {
                "change_frames": changed,
                "encoded_frames": 0,
                "cache_hits": 0,
                "evictions": 0,
            },
        )
