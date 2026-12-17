"""Display the guest desktop and forward window input to OSWorld."""

import argparse
import io
import json
import queue
import subprocess
import threading
import time
import tkinter as tk
from collections import deque

from PIL import Image, ImageTk


def receive(stream, inbox):
    try:
        for line in stream:
            packet = json.loads(line)
            if packet["kind"] == "frame":
                size = packet["bytes"]
                if not 0 < size <= 16 * 1024**2:
                    raise ValueError("Invalid frame size")
                data = stream.read(size)
                if len(data) != size:
                    raise EOFError("Truncated frame")
                packet["data"] = data
            inbox.put(packet)
            if packet["kind"] == "end":
                return
        raise EOFError("Host disconnected")
    except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
        inbox.put({"kind": "error", "reason": str(exc)})


def run(host, label, width):
    root = tk.Tk()
    root.title("Helljumper · OSWorld 2.1")
    root.resizable(False, False)
    height = width * 9 // 16
    task = tk.Label(
        root, wraplength=width - 20, justify="left", text="等待测试桌面", pady=8
    )
    task.pack()
    screen = tk.Canvas(
        root, width=width, height=height, bg="black", highlightthickness=0
    )
    screen.pack()
    picture = screen.create_image(0, 0, anchor="nw")
    inbox = queue.Queue(2)
    proc = subprocess.Popen(host, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    threading.Thread(target=receive, args=(proc.stdout, inbox), daemon=True).start()
    frame = generation = None
    finished = False

    def send(**message):
        proc.stdin.write(json.dumps(message).encode() + b"\n")
        proc.stdin.flush()

    pending = deque()
    in_flight = 0
    down = None
    delayed = None

    def flush():
        nonlocal in_flight
        if frame is not None and not in_flight and pending:
            timestamp, text = pending.popleft()
            if time.monotonic() - timestamp > 3:
                pending.clear()
                status.configure(text="输入过期，已清空待发送操作")
                return
            in_flight = frame
            send(generation=generation, frame=frame, proposal=text)

    def propose(text):
        if frame is None:
            return
        if (
            text.startswith("TYPE ")
            and pending
            and pending[-1][1].startswith("TYPE ")
            and len(pending[-1][1]) < 517
        ):
            start, prior = pending.pop()
            pending.append((start, prior + text[5:]))
        elif len(pending) < 32:
            pending.append((time.monotonic(), text))
        else:
            status.configure(text="输入队列已满")
            return
        flush()

    def xy(e):
        if 0 <= e.x < width and 0 <= e.y < height:
            return (
                f"{round(1000 * e.x / (width - 1))} {round(1000 * e.y / (height - 1))}"
            )

    def press(e, double=False):
        nonlocal down, delayed
        screen.focus_set()
        if double and delayed is not None:
            root.after_cancel(delayed)
            delayed = None
        down = (xy(e), double)

    def release(e):
        nonlocal down, delayed
        if not down:
            return
        start, double = down
        down = None
        end = xy(e)
        if not start or not end:
            return
        if any(
            abs(int(a) - int(b)) > 4
            for a, b in zip(start.split(), end.split(), strict=True)
        ):
            propose(f"DRAG {start} {end}")
        elif double:
            propose(f"DOUBLE_CLICK {end}")
        else:
            current = generation
            delayed = root.after(
                250, lambda: propose(f"CLICK {end}") if generation == current else None
            )

    def key(e):
        name = e.keysym.lower()
        name = {
            "return": "enter",
            "escape": "esc",
            "prior": "pageup",
            "next": "pagedown",
        }.get(name, name)
        modifiers = []
        if e.state & (0x4 | 0x8):
            modifiers.append("ctrl")
        if e.state & 0x10:
            modifiers.append("alt")
        if e.state & 1:
            modifiers.append("shift")
        if (
            len(e.char) == 1
            and e.char.isprintable()
            and e.char.isascii()
            and not set(modifiers) - {"shift"}
        ):
            propose("TYPE " + e.char)
        elif (
            name
            in {
                "enter",
                "esc",
                "tab",
                "space",
                "up",
                "down",
                "left",
                "right",
                "home",
                "end",
                "pageup",
                "pagedown",
                "delete",
                "backspace",
                "insert",
            }
            or (len(name) == 1 and name.isalnum())
            or name in {f"f{i}" for i in range(1, 13)}
        ):
            propose(
                "HOTKEY " + "+".join([*modifiers, name])
                if modifiers
                else "PRESS " + name
            )
        return "break"

    screen.bind("<ButtonPress-1>", press)
    screen.bind("<Double-ButtonPress-1>", lambda e: press(e, True))
    screen.bind("<ButtonRelease-1>", release)
    for button in ("<Button-2>", "<Button-3>"):
        screen.bind(
            button, lambda e: propose("RIGHT_CLICK " + xy(e)) if xy(e) else None
        )
    screen.bind("<KeyPress>", key)
    screen.bind(
        "<MouseWheel>", lambda e: propose("SCROLL UP" if e.delta > 0 else "SCROLL DOWN")
    )
    tk.Button(root, text="提交当前任务", command=lambda: propose("DONE")).pack(pady=6)
    status = tk.Label(root, text="")
    status.pack()

    def update():
        nonlocal frame, generation, finished, in_flight, down, delayed
        try:
            packet = inbox.get_nowait()
        except queue.Empty:
            root.after(10, update)
            return
        match packet["kind"]:
            case "hello":
                if packet["protocol"] != 1:
                    raise ValueError("Unsupported protocol")
                send(system=label, interface=f"mac-window-{width}x{height}")
            case "begin":
                generation = packet["generation"]
                task.configure(text=packet["instruction"])
                screen.focus_set()
                status.configure(text="")
                send(ready=True)
            case "frame":
                with Image.open(io.BytesIO(packet["data"])) as image:
                    screen.photo = ImageTk.PhotoImage(image.resize((width, height)))
                screen.itemconfigure(picture, image=screen.photo)
                frame = packet["frame"]
                if packet["ack"] >= in_flight:
                    in_flight = 0
                    flush()
            case "stop":
                frame = generation = down = None
                if delayed is not None:
                    root.after_cancel(delayed)
                    delayed = None
                in_flight = 0
                pending.clear()
                screen.itemconfigure(picture, image="")
                task.configure(text="等待评分")
                send(stopped=True)
            case "end":
                finished = True
                root.destroy()
                return
            case "error":
                raise RuntimeError(packet["reason"])
        root.after(1, update)

    def failed(kind, error, traceback):
        print(error)
        root.destroy()

    root.report_callback_exception = failed
    try:
        root.after(0, update)
        root.mainloop()
    finally:
        proc.stdin.close()
        # Drain any frames queued by the reader before the host sees EOF.
        while proc.poll() is None:
            try:
                inbox.get(timeout=0.2)
            except queue.Empty:
                pass
    if not finished or proc.returncode:
        raise SystemExit("Window session interrupted")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--system", required=True, help="System label for the run report"
    )
    parser.add_argument(
        "--width", type=int, choices=(960, 1280, 1600, 1920), default=1280
    )
    parser.add_argument("host", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.host[1:] if args.host[:1] == ["--"] else args.host
    if not command:
        parser.error("Pass the OSWorld host command after --")
    run(command, args.system, args.width)
