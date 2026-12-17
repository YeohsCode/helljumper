"""MLX video and single-frame inference with Qwen3.5."""

import time
from collections import deque
from hashlib import sha256

import mlx.core as mx
import numpy as np
from mlx_vlm.utils import load_model
from PIL import Image
from tokenizers import Tokenizer

from helljumper.platforms.macos.memory import LOAD_BUDGET, require_headroom

from .temporal import native_state, pair_frames, positions, resize_grid


def preview(frame):
    return np.asarray(
        frame.pixels.resize((160, 90), Image.Resampling.BOX).convert("RGB"),
        dtype=np.int16,
    )


def changed(a, b):
    # A small moving cursor or spinner should not invalidate an entire page.
    delta = np.max(np.abs(a - b), axis=2) >= 32
    # Also detect a compact control changing on an otherwise static desktop.
    return (
        delta.mean() >= 0.01
        or delta.reshape(9, 10, 16, 10).sum(axis=(1, 3)).max() >= 40
    )


def copy_states(cache):
    # ArraysCache.state is a mutable list. Do not alias it across branches.
    return [[mx.array(v) for v in layer.state] for layer in cache]


def restore_states(cache, states):
    for layer, state in zip(cache, states, strict=True):
        layer.state = [mx.array(v) for v in state]


def patches(frames, rows, cols):
    pixels = np.stack(
        [
            np.asarray(
                f.pixels.resize((cols * 32, rows * 32), Image.Resampling.BICUBIC)
            )
            for f in frames
        ]
    )
    # Frame pair, spatial merge tiles, patch indices, RGB, time, then local pixels.
    tiles = pixels.reshape(-1, 2, rows, 2, 16, cols, 2, 16, 3)
    ordered = tiles.transpose(0, 2, 5, 3, 6, 8, 1, 4, 7).reshape(-1, 1536)
    return mx.array(ordered.astype(np.float32) / 127.5 - 1)


class Engine:
    def __init__(
        self,
        name,
        path,
        window_ms,
        *,
        load_budget=LOAD_BUDGET,
        bits=16,
        max_pixels=230400,
        reuse_visual=False,
        refresh_pages=True,
    ):
        self.streaming = name == "efficientstream-mlx"
        self.refresh_pages = refresh_pages
        self.window_ms = window_ms
        self.max_pixels = max_pixels
        self.reuse_visual = reuse_visual
        self.tok = Tokenizer.from_file(str(path / "tokenizer.json"))
        require_headroom(reserve=load_budget)
        mx.set_cache_limit(32 * 1024**2)
        self.model = load_model(path)
        require_headroom(reserve=0)
        self.lm = self.model.language_model
        if bits not in (4, 8, 16):
            raise ValueError("Supported precisions: 4, 8, 16")
        self.bits = bits
        if bits != 16:
            from mlx import nn

            nn.quantize(
                self.lm,
                bits=bits,
                group_size=64,
                class_predicate=lambda _, layer: isinstance(layer, nn.Linear),
            )
            mx.eval(self.lm.parameters())
        self.pad = "<|video_pad|>" if self.streaming else "<|image_pad|>"
        self.pad_id = self.tok.token_to_id(self.pad)
        self.ends = {
            self.tok.token_to_id(tag) for tag in ("<|im_end|>", "<|endoftext|>")
        }
        self.quiet = {self.tok.token_to_id(tag) for tag in ("</Silence>", "</Standby>")}
        if self.streaming and None in self.quiet:
            raise ValueError("Missing EfficientStream state tokens")
        self.reset()

    def reset(self):
        self.cache = self.lm.make_cache()
        self.kv = [c for c in self.cache if hasattr(c, "keys")]
        self.recurrent = [c for c in self.cache if not hasattr(c, "keys")]
        if len(self.kv) != 6 or len(self.recurrent) != 18:
            raise ValueError("Unexpected Qwen3.5 cache layout")
        self.pos = 0
        self.turns = deque()
        self.last_frame = None
        self.previous_visual = None
        self.page = None
        self.previous_preview = None
        self.system_state = None
        self.system_ids = []
        self.page_index = 0

    def page_changed(self, actual):
        first = preview(actual[0])
        last = first if len(actual) == 1 else preview(actual[-1])
        previous = self.previous_preview if len(actual) == 1 else first
        self.previous_preview = last
        if self.page is None:
            self.page = first
            return False
        if not changed(self.page, last) or changed(previous, last):
            return False
        self.page = last
        return True

    def evict(self, start):
        # Retain the instruction and first turn. Keep absolute rotary positions for remaining keys.
        count = 0
        while len(self.turns) > 1 and self.turns[1][0] <= start - self.window_ms:
            _, length = self.turns[1]
            del self.turns[1]
            prefix = self.turns[0][1]
            for layer in self.kv:
                layer.state = tuple(
                    mx.concatenate(
                        [a[:, :, :prefix], a[:, :, prefix + length :]], axis=2
                    )
                    for a in layer.state
                )
            count += 1
        return count

    def prompt(self, block, labels, chunk, instruction, *, stream_system=None):
        instruction = instruction.replace("<|", "＜|")
        if not self.streaming:
            return (
                (
                    f"<|im_start|>system\n{stream_system}<|im_end|>\n"
                    if stream_system
                    else ""
                )
                + f"<|im_start|>user\n{block}\n{instruction}"
                + ("" if stream_system else "\nDescribe the visible state only.")
                + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
            )
        visual = "".join(f"<{label:.1f} seconds>{block}" for label in labels)
        visual += f"<{chunk.start_ms / 1000:.1f}-{chunk.end_ms / 1000:.1f} seconds>"
        if self.turns:
            text = "<|im_start|>user\n" + visual
        elif stream_system:
            text = (
                f"<|im_start|>system\n{stream_system}<|im_end|>\n"
                f"<|im_start|>user\n{visual}\n{instruction}"
            )
        else:
            text = (
                "<|im_start|>system\nReport visible changes in this stream. Emit </Silence> alone "
                "when nothing is ready. Start observations with </Observe> and summaries with "
                "</Summary>. Give timestamps in seconds. Never predict future frames. "
                "Report visible labels and colors. A button label does not indicate a completed action."
                f"<|im_end|>\n<|im_start|>user\n{visual}\nObserve this task without acting: {instruction}"
            )
        return text + "<|im_end|>\n<|im_start|>assistant\n"

    def turn_ids(self, block, labels, chunk, command):
        prompt = self.prompt(
            block, labels, chunk, command.text, stream_system=command.stream_system
        )
        ids = self.tok.encode(prompt, add_special_tokens=False).ids
        if self.streaming and not self.turns:
            if self.system_state is None:
                # Save only the system turn, never its first screenshot.
                end = next(i for i, token in enumerate(ids) if token in self.ends) + 1
                self.system_ids = ids[:end]
                self.forward(self.system_ids, [list(range(end))] * 3)
                self.system_state = copy_states(self.cache)
                self.pos = end
            if ids[: len(self.system_ids)] != self.system_ids:
                raise ValueError("System instruction changed without a stream reset")
            ids = ids[len(self.system_ids) :]
        return ids

    def forward(self, ids, coords, features=None, *, cache=None, blocked=()):
        tokens = mx.array([ids])
        embeds = self.lm.model.embed_tokens(tokens)
        if features is not None:
            indices = [i for i, t in enumerate(ids) if t == self.pad_id]
            if len(indices) != features.shape[0]:
                raise ValueError("Visual projection count mismatch")
            embeds[0, mx.array(indices)] = features.astype(embeds.dtype)
        out = self.lm(
            tokens,
            inputs_embeds=embeds,
            cache=self.cache if cache is None else cache,
            position_ids=mx.array(coords)[:, None, :],
            logits_to_keep=1,
        )
        logits = out.logits[0, -1]
        if blocked:
            logits[mx.array(blocked)] = -float("inf")
        answer = mx.argmax(logits)
        mx.eval(answer)
        return answer.item()

    def encode_frames(self, frames, rows, cols):
        tower = self.model.vision_tower
        data = patches(frames, rows, cols).astype(tower.patch_embed.proj.weight.dtype)
        feats, _ = tower(data, mx.array([[len(frames) // 2, rows * 2, cols * 2]]))
        return feats

    def stream_question(self, question, limit=96):
        """Branch from the live stream. No screenshot or new visual encoding."""
        if not self.streaming or not self.turns:
            raise ValueError("An active video stream is required")
        require_headroom(reserve=0)
        cache = self.lm.make_cache()
        restore_states(cache, (layer.state for layer in self.cache))
        prompt = (
            "<|im_start|>user\n"
            + question.replace("<|", "＜|")
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        ids = self.tok.encode(prompt, add_special_tokens=False).ids
        coords, pos = positions(ids, self.pad_id, 0, 0, 0, self.pos)
        return self._answer(cache, ids, coords, pos, None, limit)

    def final_question(self, question, limit=96, *, current_frame=None):
        """Use the live stream by default, or inspect an explicitly supplied still."""
        if current_frame is None and self.streaming:
            return self.stream_question(question, limit)
        if current_frame is None and self.last_frame is None:
            raise ValueError("A question requires a frame or an active video stream")
        require_headroom(reserve=0)
        frame = self.last_frame if current_frame is None else current_frame
        rows, cols = resize_grid(*frame.pixels.size, self.max_pixels)
        # A temporal patch needs two frames. Never mix in an earlier UI state.
        features = self.encode_frames([frame, frame], rows, cols)
        visual = "<|vision_start|>" + self.pad * (rows * cols) + "<|vision_end|>"
        prompt = (
            "<|im_start|>system\n只根据当前截图回答。先读出界面原文，再根据控件外观判断。"
            "按钮上的操作名称不能证明操作已执行。<|im_end|>\n"
            f"<|im_start|>user\n{visual}\n"
            + question.replace("<|", "＜|")
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        ids = self.tok.encode(prompt, add_special_tokens=False).ids
        coords, pos = positions(ids, self.pad_id, rows, cols, 1, 0)
        # Isolate both the attention keys and the recurrent state, sharing weights.
        cache = self.lm.make_cache()
        return self._answer(cache, ids, coords, pos, features, limit)

    def _answer(self, cache, ids, coords, pos, features, limit):
        tags = ("</Silence>", "</Standby>", "</Observe>", "</Summary>", "<think>")
        blocked = [t for tag in tags if (t := self.tok.token_to_id(tag)) is not None]
        token = self.forward(ids, coords, features, cache=cache, blocked=blocked)
        generated = []
        while token not in self.ends and len(generated) < limit:
            if len(generated) % 8 == 0:
                require_headroom(reserve=0)
            generated.append(token)
            token = self.forward([token], [[pos]] * 3, cache=cache)
            pos += 1
        require_headroom(reserve=0)
        answer = self.tok.decode(generated, skip_special_tokens=False).strip()
        return answer.removeprefix("</Response>").strip()

    def update(self, chunk, command, stop):
        require_headroom(reserve=0)
        tic = time.monotonic_ns()
        if not self.streaming:
            self.reset()
        actual = chunk.frames if self.streaming else chunk.frames[-1:]
        evicted = self.evict(chunk.start_ms)
        before = self.kv[0].offset
        frames, labels = pair_frames(actual)
        rows, cols = resize_grid(*frames[0].pixels.size, self.max_pixels)
        block = "<|vision_start|>" + self.pad * (rows * cols) + "<|vision_end|>"
        ids = self.turn_ids(block, labels, chunk, command)
        coords, self.pos = positions(
            ids, self.pad_id, rows, cols, len(labels), self.pos
        )
        # Only the vision tower is independent of absolute time. Every input
        # still advances the LM with fresh temporal labels and rotary positions.
        reused = False
        if self.streaming and self.reuse_visual:
            key = tuple(
                (f.pixels.size, f.pixels.mode, sha256(f.pixels.tobytes()).digest())
                for f in frames
            )
            if self.previous_visual is not None and self.previous_visual[0] == key:
                feats = self.previous_visual[1]
                reused = True
            else:
                feats = self.encode_frames(frames, rows, cols)
                self.previous_visual = (key, feats)
        else:
            feats = self.encode_frames(frames, rows, cols)
        token = self.forward(ids, coords, feats)
        first = (time.monotonic_ns() - tic) / 1e6
        generated = []
        tail = []
        while token not in self.ends and not stop.is_set():
            if len(generated) % 8 == 0:
                require_headroom(reserve=0)
            generated.append(token)
            if token in self.quiet or len(generated) >= 64:
                tail.append(token)
                break
            token = self.forward([token], [[self.pos]] * 3)
            self.pos += 1
        # Compare against the previous page before discarding it, or the model
        # will miss the transition. Commit the new page and its actual reply
        # once, using the existing visual embeddings (no second vision pass).
        refreshed = self.streaming and self.refresh_pages and self.page_changed(actual)
        carried = before > 0
        if self.streaming:
            end = self.tok.encode("<|im_end|>\n", add_special_tokens=False).ids
            if refreshed:
                restore_states(self.cache, self.system_state)
                self.turns.clear()
                self.page_index += 1
                before = 0
                ids = self.turn_ids(block, labels, chunk, command)
                coords, self.pos = positions(
                    ids, self.pad_id, rows, cols, len(labels), len(self.system_ids)
                )
                self.forward(ids, coords, feats)
                tail = generated
            tail = tail + end
            self.forward(tail, [list(range(self.pos, self.pos + len(tail)))] * 3)
            self.pos += len(tail)
        mx.eval([layer.state for layer in self.cache])
        require_headroom(reserve=0)
        length = self.kv[0].offset
        if any(c.offset != length for c in self.kv) or any(
            c[0] is None or c[1] is None for c in self.recurrent
        ):
            raise RuntimeError("Missing recurrent state or inconsistent KV")
        self.turns.append((chunk.end_ms, length - before))
        if sum(n for _, n in self.turns) != length:
            raise RuntimeError("KV length differs from recorded turns")
        if self.streaming:
            self.last_frame = actual[-1]
        raw = self.tok.decode(generated, skip_special_tokens=False).strip()
        state = (
            native_state(raw) if self.streaming else "Response" if raw else "unknown"
        )
        return (
            state,
            raw,
            {
                "encoded_frames": 0 if reused else len(actual),
                "reused_frames": len(actual) if reused else 0,
                "padding": len(frames) - len(actual),
                "visual_tokens": feats.shape[0],
                "encoded_size": [cols * 32, rows * 32],
                "pair_seconds": labels,
                "first_token_ms": round(first, 3),
                "generated_tokens": len(generated),
                "cache_hits": int(carried),
                "page_refresh": refreshed,
                "page_index": self.page_index,
                "evictions": evicted,
                "kv_tokens": length,
                "recurrent_layers": len(self.recurrent),
                "position": self.pos,
                "retrieval": False,
                "metal_peak_bytes": mx.get_peak_memory(),
            },
        )
