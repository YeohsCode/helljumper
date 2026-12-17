"""Read-only ScreenCaptureKit adapter. Import only for live capture on macOS."""

import asyncio
import os
import queue

import CoreMedia as CM
import Foundation
import objc
import Quartz as Q
import ScreenCaptureKit as SC
from PIL import Image

from helljumper.contracts import Frame


class HJStreamSink(
    Foundation.NSObject,
    protocols=[
        objc.protocolNamed("SCStreamOutput"),
        objc.protocolNamed("SCStreamDelegate"),
    ],
):
    def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
        if kind != SC.SCStreamOutputTypeScreen or not CM.CMSampleBufferIsValid(sample):
            return
        image = CM.CMSampleBufferGetImageBuffer(sample)
        attachments = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
        status = attachments[0].get(SC.SCStreamFrameInfoStatus) if attachments else None
        if status == SC.SCFrameStatusIdle:
            image = None
        elif status != SC.SCFrameStatusComplete or image is None:
            self.drops += 1
            return
        pts = CM.CMSampleBufferGetPresentationTimeStamp(sample)
        try:
            self.buffers.put_nowait((image, pts, self.drops))
        except queue.Full:
            self.drops += 1

    def stream_didStopWithError_(self, stream, error):
        self.failure = str(error)


def rgb(buffer):
    if Q.CVPixelBufferGetPixelFormatType(buffer) != Q.kCVPixelFormatType_32BGRA:
        raise ValueError("Unsupported pixel format")
    flag = Q.kCVPixelBufferLock_ReadOnly
    if Q.CVPixelBufferLockBaseAddress(buffer, flag) != 0:
        raise RuntimeError("CVPixelBuffer lock failed")
    try:
        w, h = Q.CVPixelBufferGetWidth(buffer), Q.CVPixelBufferGetHeight(buffer)
        stride = Q.CVPixelBufferGetBytesPerRow(buffer)
        if stride < w * 4 or w * h == 0:
            raise ValueError("Invalid pixel buffer dimensions")
        data = Q.CVPixelBufferGetBaseAddress(buffer).as_buffer(stride * h)
        return Image.frombytes("RGB", (w, h), data, "raw", "BGRX", stride, 1)
    finally:
        Q.CVPixelBufferUnlockBaseAddress(buffer, flag)


async def call(register):
    loop = asyncio.get_running_loop()
    result = loop.create_future()

    def finish(value, error):
        if not result.done():
            if error:
                result.set_exception(RuntimeError(str(error)))
            else:
                result.set_result(value)

    def callback(*args):
        loop.call_soon_threadsafe(finish, args[0] if len(args) > 1 else None, args[-1])

    register(callback)
    return await asyncio.wait_for(result, 10)


async def capture(fps, window=None, *, max_width=1280):
    if not Q.CGPreflightScreenCaptureAccess():
        raise PermissionError(
            "Screen Recording denied. Use watch --fixture quote or grant access in System Settings."
        )
    # Establish the WindowServer connection before creating a window-only filter.
    main_display = Q.CGMainDisplayID()
    content = await call(
        lambda cb: (
            SC.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                True, True, cb
            )
        )
    )
    if window is not None:
        target = next((w for w in content.windows() if w.windowID() == window), None)
        if target is None:
            raise ValueError("Selected window unavailable")
        filt = SC.SCContentFilter.alloc().initWithDesktopIndependentWindow_(target)
        w, h = target.frame().size
    else:
        display = next(d for d in content.displays() if d.displayID() == main_display)
        own = [
            w
            for w in content.windows()
            if w.owningApplication()
            and w.owningApplication().processID() == os.getpid()
        ]
        filt = SC.SCContentFilter.alloc().initWithDisplay_excludingWindows_(
            display, own
        )
        w, h = display.width(), display.height()
    cfg = SC.SCStreamConfiguration.alloc().init()
    scale = float(filt.pointPixelScale())
    if max_width is not None:
        scale = min(max_width / w, scale)
    cfg.setWidth_(round(w * scale))
    cfg.setHeight_(round(h * scale))
    cfg.setPixelFormat_(Q.kCVPixelFormatType_32BGRA)
    cfg.setMinimumFrameInterval_(CM.CMTimeMake(1, min(120, max(30, fps * 2))))
    cfg.setQueueDepth_(5)
    cfg.setShowsCursor_(False)
    cfg.setCapturesAudio_(False)
    sink = HJStreamSink.alloc().init()
    sink.buffers = queue.Queue(3)
    sink.drops = 0
    sink.failure = None
    stream = SC.SCStream.alloc().initWithFilter_configuration_delegate_(filt, cfg, sink)
    ok, error = stream.addStreamOutput_type_sampleHandlerQueue_error_(
        sink, SC.SCStreamOutputTypeScreen, None, None
    )
    if not ok:
        raise RuntimeError(str(error))
    await call(stream.startCaptureWithCompletionHandler_)
    try:
        i = lost = 0
        pixels = origin = None
        while True:
            if sink.failure:
                raise RuntimeError(sink.failure)
            with objc.autorelease_pool():
                Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
                    Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.001)
                )
            if sink.buffers.empty():
                await asyncio.sleep(0.005)
                continue
            buffer, pts, drops = sink.buffers.get_nowait()
            stamp = CM.CMTimeGetSeconds(pts)
            if origin is None:
                origin = stamp
            idle = buffer is None
            if idle:
                # Only a positive SCK idle notification can extend a still frame.
                if pixels is None or drops != lost:
                    continue
            else:
                pixels = rgb(buffer)
            del buffer
            reason = f"capture_dropped_{drops - lost}" if drops > lost else None
            lost = drops
            yield Frame(
                i,
                round((stamp - origin) * 1000),
                pixels,
                0,
                window or 0,
                scale,
                reason,
                idle,
            )
            i += 1
    finally:
        await call(stream.stopCaptureWithCompletionHandler_)
