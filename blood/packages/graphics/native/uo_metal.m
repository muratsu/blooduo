// macOS Metal offscreen renderer for `blooduo.graphics` (uo_metal_* C ABI).
//
// Self-contained: pans the backend-neutral command stream (driven by
// `metal_backend.blood`) onto RGBA8Unorm Metal textures/render targets and
// runtime-compiled MSL shaders that mirror `software.blood`'s byte math:
// point/linear clamped sampling, hue LUT lookup, land lighting, colored-light
// curve table, shadow, spectral, gump offset and straight-alpha blending.
// The backbuffer texture is backed by an IOSurfaceRef exposed to callers so a
// native UI host can bind it as an external texture.

#import <Foundation/Foundation.h>
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <CoreVideo/CoreVideo.h>
#import <IOSurface/IOSurface.h>
#if defined(__APPLE__) && __has_include(<os/signpost.h>)
#import <os/signpost.h>
#define UO_METAL_HAS_SIGNPOSTS 1
#else
#define UO_METAL_HAS_SIGNPOSTS 0
#endif

#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>

int64_t uo_metal_open_url(const uint8_t *bytes, size_t length) {
    @autoreleasepool {
        if (!bytes || length == 0) return 0;
        NSString *text = [[NSString alloc] initWithBytes:bytes length:length encoding:NSUTF8StringEncoding];
        if (!text) return 0;
        NSURL *url = [NSURL URLWithString:text];
        if (!url) return 0;
        return [[NSWorkspace sharedWorkspace] openURL:url] ? 1 : 0;
    }
}

uint64_t uo_metal_clipboard_read(uint8_t *dst, size_t capacity) {
    @autoreleasepool {
        NSString *text = [NSPasteboard.generalPasteboard stringForType:NSPasteboardTypeString];
        NSUInteger n = [text lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
        if (n && dst && n <= capacity) memcpy(dst, text.UTF8String, n);
        return n;
    }
}

void uo_metal_clipboard_write(const uint8_t *bytes, size_t length) {
    @autoreleasepool {
        NSString *text = [[[NSString alloc] initWithBytes:bytes length:length
            encoding:NSUTF8StringEncoding] autorelease];
        if (text.length) {
            NSPasteboard *board = NSPasteboard.generalPasteboard;
            [board clearContents];
            [board setString:text forType:NSPasteboardTypeString];
        }
    }
}

// ---------------------------------------------------------------------------
// Native NSWindow state/effects for the app window runtime (uo_metal_window_*).
//
// pkg/ui keeps its host handle opaque, so the adapter locates the single
// standard NSWindow owned by the app through NSApp (main/key window first, then
// visible standard windows). Every entry point is main-thread guarded and
// returns 0/None safely when no AppKit window exists (headless/stub hosts).
//
// Borderless uses the existing AppKit full-size content view (already enabled
// by pkg/ui) plus hidden traffic-light buttons, no shadow and a reduced style
// mask; Titled is retained because plain NSWindow borderless masks cannot
// become key windows and would break keyboard input.
// ---------------------------------------------------------------------------

static NSWindow *uo_metal_find_window(void) {
    if (![NSThread isMainThread]) return nil;
    NSApplication *app = NSApp;
    if (!app) return nil;
    NSWindow *main = app.mainWindow;
    if (main && ![main isKindOfClass:[NSPanel class]] && main.contentView) return main;
    NSWindow *key = app.keyWindow;
    if (key && ![key isKindOfClass:[NSPanel class]] && key.contentView) return key;
    NSArray<NSWindow *> *wins = app.windows;
    for (NSWindow *cand in wins) {
        if ([cand isKindOfClass:[NSPanel class]] || !cand.contentView) continue;
        if (cand.isVisible) return cand;
    }
    for (NSWindow *cand in wins) {
        if ([cand isKindOfClass:[NSPanel class]] || !cand.contentView) continue;
        return cand;
    }
    return nil;
}

// Supplemental native pointer events for right/other mouse buttons. The pinned
// `pkg/ui` AppKit host only translates left-button events into HostEvents and
// forwards right/other events to NSApp; this guarded adapter observes those
// dispatched events and queues button identity + logical point coordinates for
// `UiWindowBackend.poll_events` to merge into the backend-neutral stream.
#define UO_POINTER_QUEUE_CAP 128u
typedef struct UoNativePointerEvent {
    uint32_t kind;   // 1 down, 2 up, 3 drag/move
    uint32_t button; // 1 right, 2 middle, 3 XButton1, 4 XButton2
    int32_t x16;
    int32_t y16;
    uint32_t mods;
} UoNativePointerEvent;

static pthread_mutex_t uo_pointer_mu = PTHREAD_MUTEX_INITIALIZER;
static UoNativePointerEvent uo_pointer_queue[UO_POINTER_QUEUE_CAP];
static uint32_t uo_pointer_head = 0u;
static uint32_t uo_pointer_tail = 0u;
static id uo_pointer_monitor = nil;
static bool uo_pointer_monitor_tried = false;

static uint32_t uo_native_translate_mods(NSEventModifierFlags flags) {
    uint32_t m = 0u;
    if (flags & NSEventModifierFlagCommand) m |= 1u;
    if (flags & NSEventModifierFlagShift)   m |= 2u;
    if (flags & NSEventModifierFlagOption)  m |= 4u;
    if (flags & NSEventModifierFlagControl) m |= 8u;
    return m;
}

static NSView *uo_find_ui_metal_view(NSView *view) {
    if (!view) return nil;
    if ([NSStringFromClass(view.class) isEqualToString:@"UiMetalView"]) return view;
    NSArray<NSView *> *subs = view.subviews;
    for (NSUInteger i = 0u; i < subs.count; i++) {
        NSView *found = uo_find_ui_metal_view(subs[i]);
        if (found) return found;
    }
    return nil;
}

static bool uo_metal_window_is_borderless(NSWindow *win) {
    if (!win) return false;
    NSWindowStyleMask mask = win.styleMask;
    if ((mask & NSWindowStyleMaskTitled) == 0) return true;
    return (mask & NSWindowStyleMaskClosable) == 0;
}

static void uo_metal_window_set_chrome_visible(NSWindow *win, BOOL visible) {
    if (!win) return;
    NSButton *close_b = [win standardWindowButton:NSWindowCloseButton];
    NSButton *mini_b = [win standardWindowButton:NSWindowMiniaturizeButton];
    NSButton *zoom_b = [win standardWindowButton:NSWindowZoomButton];
    if (close_b) close_b.hidden = !visible;
    if (mini_b) mini_b.hidden = !visible;
    if (zoom_b) zoom_b.hidden = !visible;
}

int64_t uo_metal_window_state(uint64_t host, int64_t *out, size_t out_len) {
    (void)host;
    if (!out || out_len < 14 || ![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        NSWindowStyleMask mask = win.styleMask;
        bool fullscreen = (mask & NSWindowStyleMaskFullScreen) != 0;
        bool borderless = uo_metal_window_is_borderless(win);
        bool maximized = [win isZoomed] ? true : false;
        NSRect frame = win.frame;
        NSRect content = [win contentRectForFrameRect:frame];
        if (content.size.width <= 0.0 || content.size.height <= 0.0) {
            NSView *cv = win.contentView;
            if (cv) {
                content = NSMakeRect(frame.origin.x, frame.origin.y,
                    cv.bounds.size.width, cv.bounds.size.height);
            } else {
                content = frame;
            }
        }
        double left = content.origin.x - frame.origin.x;
        double bottom = content.origin.y - frame.origin.y;
        double right = (frame.origin.x + frame.size.width) - (content.origin.x + content.size.width);
        double top = (frame.origin.y + frame.size.height) - (content.origin.y + content.size.height);
        if (left < 0.0) left = 0.0;
        if (bottom < 0.0) bottom = 0.0;
        if (right < 0.0) right = 0.0;
        if (top < 0.0) top = 0.0;
        out[0] = 1;
        out[1] = borderless ? 1 : 0;
        out[2] = maximized ? 1 : 0;
        out[3] = fullscreen ? 1 : 0;
        out[4] = (int64_t)llround((double)frame.origin.x);
        out[5] = (int64_t)llround((double)frame.origin.y);
        out[6] = (int64_t)llround((double)frame.size.width);
        out[7] = (int64_t)llround((double)frame.size.height);
        out[8] = (int64_t)llround((double)content.size.width);
        out[9] = (int64_t)llround((double)content.size.height);
        out[10] = (int64_t)llround(top);
        out[11] = (int64_t)llround(left);
        out[12] = (int64_t)llround(right);
        out[13] = (int64_t)llround(bottom);
        return 14;
    }
}

static void uo_metal_window_apply_standard_chrome_to(NSWindow *win) {
    if (!win) return;
    if ((win.styleMask & NSWindowStyleMaskFullScreen) != 0) return;
    NSRect old_frame = win.frame;
    NSRect old_content = [win contentRectForFrameRect:old_frame];
    NSSize content_size = old_content.size;
    if (content_size.width <= 0.0 || content_size.height <= 0.0) content_size = old_frame.size;
    CGFloat top_y = old_frame.origin.y + old_frame.size.height;
    NSWindowStyleMask desired = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
    [CATransaction setDisableActions:YES];
    if (win.styleMask != desired) [win setStyleMask:desired];
    win.titlebarAppearsTransparent = NO;
    win.titleVisibility = NSWindowTitleVisible;
    win.hasShadow = YES;
    if (@available(macOS 11.0, *)) {
        win.titlebarSeparatorStyle = NSTitlebarSeparatorStyleAutomatic;
    }
    win.collectionBehavior |= NSWindowCollectionBehaviorFullScreenPrimary;
    uo_metal_window_set_chrome_visible(win, YES);
    if (win.contentView) {
        win.contentView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    }
    [win setContentSize:content_size];
    NSRect next_frame = win.frame;
    CGFloat new_top = next_frame.origin.y + next_frame.size.height;
    if (fabs((double)(new_top - top_y)) > 0.5) {
        next_frame.origin.y = top_y - next_frame.size.height;
        [win setFrameOrigin:next_frame.origin];
    }
}

int64_t uo_metal_window_apply_standard_chrome(uint64_t host) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        uo_metal_window_apply_standard_chrome_to(win);
        return 1;
    }
}

// Sets the client/content area to `w_pt x h_pt` logical points. The pinned
// `pkg/ui` shell sizes titled windows by frame height (`setFrame:`) because its
// own windows use full-size content views; after Blood applies standard macOS
// chrome the frame also contains the titlebar. Resizing the content rect here
// keeps the game's logical viewport identical to the actual input coordinate
// space, so pointer events and rendered content stay 1:1 on every display scale.
int64_t uo_metal_window_set_content_size(uint64_t host, uint32_t w_pt, uint32_t h_pt) {
    (void)host;
    if (![NSThread isMainThread] || w_pt < 1u || h_pt < 1u) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        if ((win.styleMask & NSWindowStyleMaskFullScreen) != 0) return 0;
        NSRect old_frame = win.frame;
        NSRect target_content = NSMakeRect(0.0, 0.0, (CGFloat)w_pt, (CGFloat)h_pt);
        NSRect new_frame = [win frameRectForContentRect:target_content];
        if (new_frame.size.width < 16.0) new_frame.size.width = 16.0;
        if (new_frame.size.height < 16.0) new_frame.size.height = 16.0;
        CGFloat top_y = old_frame.origin.y + old_frame.size.height;
        new_frame.origin.x = old_frame.origin.x;
        new_frame.origin.y = top_y - new_frame.size.height;
        [CATransaction setDisableActions:YES];
        [win setFrame:new_frame display:NO];
        return 1;
    }
}

// Toggles user edge-resizing while preserving standard frame/content geometry.
// ClassicUO disables resizing on LoginScene and restores it for GameScene.
int64_t uo_metal_window_set_resizable(uint64_t host, uint64_t resizable) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        if ((win.styleMask & NSWindowStyleMaskFullScreen) != 0) return 0;
        BOOL want = resizable != 0u;
        BOOL has = (win.styleMask & NSWindowStyleMaskResizable) != 0;
        if (has != want) {
            NSRect old_frame = win.frame;
            NSRect old_content = [win contentRectForFrameRect:old_frame];
            NSSize content_size = old_content.size;
            if (content_size.width <= 0.0 || content_size.height <= 0.0) content_size = old_frame.size;
            CGFloat top_y = old_frame.origin.y + old_frame.size.height;
            NSWindowStyleMask mask = win.styleMask;
            if (want) mask |= NSWindowStyleMaskResizable;
            else mask &= ~NSWindowStyleMaskResizable;
            [CATransaction setDisableActions:YES];
            [win setStyleMask:mask];
            [win setContentSize:content_size];
            NSRect next_frame = win.frame;
            CGFloat new_top = next_frame.origin.y + next_frame.size.height;
            if (fabs((double)(new_top - top_y)) > 0.5) {
                next_frame.origin.y = top_y - next_frame.size.height;
                [win setFrameOrigin:next_frame.origin];
            }
        }
        return 1;
    }
}

int64_t uo_metal_window_set_borderless(uint64_t host, uint64_t borderless) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        bool want = borderless != 0u;
        bool current = uo_metal_window_is_borderless(win);
        if (current == want) {
            if (!want) uo_metal_window_apply_standard_chrome_to(win);
            return 1;
        }
        if ((win.styleMask & NSWindowStyleMaskFullScreen) != 0) return 0;
        if (!want) {
            uo_metal_window_apply_standard_chrome_to(win);
            return 1;
        }
        NSRect old_frame = win.frame;
        NSRect old_content = [win contentRectForFrameRect:old_frame];
        NSSize content_size = old_content.size;
        if (content_size.width <= 0.0 || content_size.height <= 0.0) content_size = old_frame.size;
        CGFloat top_y = old_frame.origin.y + old_frame.size.height;
        NSWindowStyleMask desired = NSWindowStyleMaskTitled | NSWindowStyleMaskResizable
            | NSWindowStyleMaskFullSizeContentView;
        [CATransaction setDisableActions:YES];
        [win setStyleMask:desired];
        win.titlebarAppearsTransparent = YES;
        win.titleVisibility = NSWindowTitleHidden;
        win.hasShadow = NO;
        if (@available(macOS 11.0, *)) {
            win.titlebarSeparatorStyle = NSTitlebarSeparatorStyleNone;
        }
        win.collectionBehavior |= NSWindowCollectionBehaviorFullScreenPrimary;
        uo_metal_window_set_chrome_visible(win, NO);
        if (win.contentView) {
            win.contentView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        }
        [win setContentSize:content_size];
        NSRect next_frame = win.frame;
        CGFloat new_top = next_frame.origin.y + next_frame.size.height;
        if (fabs((double)(new_top - top_y)) > 0.5) {
            next_frame.origin.y = top_y - next_frame.size.height;
            [win setFrameOrigin:next_frame.origin];
        }
        return 1;
    }
}

int64_t uo_metal_window_maximize(uint64_t host) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        if (![win isZoomed]) [win zoom:nil];
        return 1;
    }
}

int64_t uo_metal_window_restore(uint64_t host) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        if ([win isZoomed]) [win zoom:nil];
        return 1;
    }
}

int64_t uo_metal_window_set_fullscreen(uint64_t host, uint64_t fullscreen) {
    (void)host;
    if (![NSThread isMainThread]) return 0;
    @autoreleasepool {
        NSWindow *win = uo_metal_find_window();
        if (!win) return 0;
        bool want = fullscreen != 0u;
        bool current = (win.styleMask & NSWindowStyleMaskFullScreen) != 0;
        if (current == want) return 1;
        win.collectionBehavior |= NSWindowCollectionBehaviorFullScreenPrimary;
        [win toggleFullScreen:nil];
        return 1;
    }
}

static void uo_pointer_queue_push(uint32_t kind, uint32_t button, int32_t x16, int32_t y16, uint32_t mods) {
    pthread_mutex_lock(&uo_pointer_mu);
    uint32_t next = (uo_pointer_tail + 1u) % UO_POINTER_QUEUE_CAP;
    if (next != uo_pointer_head) {
        uo_pointer_queue[uo_pointer_tail] = (UoNativePointerEvent){
            .kind = kind, .button = button, .x16 = x16, .y16 = y16, .mods = mods,
        };
        uo_pointer_tail = next;
    }
    pthread_mutex_unlock(&uo_pointer_mu);
}

static void uo_native_pointer_observe(NSEvent *e, uint32_t kind, uint32_t button) {
    if (!e || !e.window) return;
    NSWindow *win = e.window;
    NSView *root = win.contentView;
    if (!root) return;
    NSView *metal = uo_find_ui_metal_view(root);
    if (!metal) return;
    NSPoint win_pt = e.locationInWindow;
    NSPoint root_pt = [root convertPoint:win_pt fromView:nil];
    NSView *hit = [root hitTest:root_pt];
    if (hit != nil && hit != metal && ![hit isDescendantOf:metal]) return;
    NSPoint pt = [metal convertPoint:win_pt fromView:nil];
    int32_t x16 = (int32_t)lround((double)pt.x * 16.0);
    int32_t y16 = (int32_t)lround((double)pt.y * 16.0);
    uo_pointer_queue_push(kind, button, x16, y16, uo_native_translate_mods(e.modifierFlags));
}

static void uo_pointer_monitor_install(void) {
    if (uo_pointer_monitor_tried || ![NSThread isMainThread]) return;
    uo_pointer_monitor_tried = true;
    NSEventMask mask = NSEventMaskRightMouseDown | NSEventMaskRightMouseUp
        | NSEventMaskRightMouseDragged | NSEventMaskOtherMouseDown
        | NSEventMaskOtherMouseUp | NSEventMaskOtherMouseDragged;
    @autoreleasepool {
        id monitor = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent *(NSEvent *e) {
            NSEventType t = e.type;
            if (t == NSEventTypeRightMouseDown) {
                uo_native_pointer_observe(e, 1u, 1u);
            } else if (t == NSEventTypeRightMouseUp) {
                uo_native_pointer_observe(e, 2u, 1u);
            } else if (t == NSEventTypeRightMouseDragged) {
                uo_native_pointer_observe(e, 3u, 1u);
            } else if (t == NSEventTypeOtherMouseDown || t == NSEventTypeOtherMouseUp
                || t == NSEventTypeOtherMouseDragged) {
                NSInteger raw = e.buttonNumber;
                uint32_t button = raw == 2 ? 2u : (raw == 3 ? 3u : (raw >= 4 ? 4u : 0u));
                if (button != 0u) {
                    uint32_t kind = t == NSEventTypeOtherMouseDown ? 1u
                        : (t == NSEventTypeOtherMouseUp ? 2u : 3u);
                    uo_native_pointer_observe(e, kind, button);
                }
            }
            return e;
        }];
        uo_pointer_monitor = monitor ? [monitor retain] : nil;
    }
}

uint64_t uo_metal_pointer_event_pop(uint32_t *out) {
    if (!out) return 0u;
    uo_pointer_monitor_install();
    UoNativePointerEvent ev;
    uint64_t ok = 0u;
    pthread_mutex_lock(&uo_pointer_mu);
    if (uo_pointer_head != uo_pointer_tail) {
        ev = uo_pointer_queue[uo_pointer_head];
        uo_pointer_head = (uo_pointer_head + 1u) % UO_POINTER_QUEUE_CAP;
        ok = 1u;
    }
    pthread_mutex_unlock(&uo_pointer_mu);
    if (ok) {
        out[0] = ev.kind;
        out[1] = ev.button;
        out[2] = (uint32_t)ev.x16;
        out[3] = (uint32_t)ev.y16;
        out[4] = ev.mods;
    }
    return ok;
}

// The game host is a single AppKit window. Keep cursor updates off the GPU
// path and let AppKit handle backing-scale changes and pointer motion.
static NSCursor *uo_cursors[32];
static CGFloat uo_cursor_slot_scale[32];
static NSCursor *uo_active_cursor;
static CGFloat uo_cursor_scale = 1;

static int uo_cursor_slot(uint16_t graphic) {
    if (graphic >= 0x206A && graphic <= 0x2079) return graphic - 0x206A;
    if (graphic >= 0x2053 && graphic <= 0x2062) return 16 + graphic - 0x2053;
    return -1;
}

static void uo_cursor_restore(void) {
    if (uo_active_cursor && NSCursor.currentCursor == uo_active_cursor)
        [NSCursor.arrowCursor set];
    uo_active_cursor = nil;
}

uint64_t uo_metal_cursor_select(uint16_t graphic, float scale) {
    if (![NSThread isMainThread]) return 1;
    @autoreleasepool {
        CGFloat size = isfinite(scale) && scale > 0 ? MIN(scale, 4.0) : 1.0;
        if (size != uo_cursor_scale || (graphic == 0 && uo_active_cursor)) {
            uo_cursor_restore();
            for (int i = 0; i < 32; i++) {
                [uo_cursors[i] release];
                uo_cursors[i] = nil;
                uo_cursor_slot_scale[i] = 0;
            }
            uo_cursor_scale = size;
        }
        int slot = uo_cursor_slot(graphic);
        if (slot >= 0 && uo_cursors[slot] && uo_cursor_slot_scale[slot] != uo_cursor_scale) {
            [uo_cursors[slot] release];
            uo_cursors[slot] = nil;
            uo_cursor_slot_scale[slot] = 0;
        }
        NSWindow *window = NSApp.keyWindow;
        NSView *view = window.contentView;
        if (slot < 0 || !NSApp.isActive || !view ||
            !NSPointInRect([view convertPoint:window.mouseLocationOutsideOfEventStream fromView:nil], view.bounds)) {
            uo_cursor_restore();
            return 1;
        }
        NSCursor *cursor = uo_cursors[slot];
        if (!cursor) return 0;
        if (cursor != NSCursor.currentCursor) [cursor set];
        uo_active_cursor = cursor;
        return 1;
    }
}

void uo_metal_cursor_load(uint16_t graphic, uint32_t w, uint32_t h, const uint32_t *pixels, size_t len) {
    int slot = uo_cursor_slot(graphic);
    if (slot < 0 || ![NSThread isMainThread]) return;
    @autoreleasepool {
        // Rebuild even when the slot already exists: a backing/DPI scale change
        // keeps the same graphic id but requires new scaled art and hotspot.
        if (uo_cursors[slot]) {
            [uo_cursors[slot] release];
            uo_cursors[slot] = nil;
        }
        // Cache a fallback for incomplete data sets as well.
        uo_cursors[slot] = [NSCursor.arrowCursor retain];
        uo_cursor_slot_scale[slot] = uo_cursor_scale;
        if (!pixels || w < 2 || h < 2 || w > 256 || h > 256 || len != (size_t)w*h) return;
        // Find the green hotspot marker on the source pixel grid before scaling.
        int hot_src_x = 0, hot_src_y = 0;
        for (uint32_t y = 0; y < h; y++) {
            for (uint32_t x = 0; x < w; x++) {
                if (pixels[y*w+x] == 0xff00ff00) {
                    if (!x) hot_src_y = (int)y;
                    if (!y) hot_src_x = (int)x;
                }
            }
        }
        // ClassicUO scales cursor surfaces by the full DPI factor with nearest
        // sampling: (int)(w * dpiScale) x (int)(h * dpiScale). Match that art
        // and hotspot scaling so 1x and 2x placement stay aligned.
        CGFloat scale = isfinite(uo_cursor_scale) && uo_cursor_scale > 0 ? MIN(uo_cursor_scale, 4.0) : 1.0;
        uint32_t sw = (uint32_t)((CGFloat)w * scale);
        uint32_t sh = (uint32_t)((CGFloat)h * scale);
        if (sw < 1u) sw = 1u;
        if (sh < 1u) sh = 1u;
        if (sw > 1024u || sh > 1024u) return;
        NSBitmapImageRep *bitmap = [[[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL pixelsWide:sw pixelsHigh:sh bitsPerSample:8
            samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
            bytesPerRow:sw*4 bitsPerPixel:32] autorelease];
        uint32_t *out = (uint32_t *)bitmap.bitmapData;
        if (!out) return;
        BOOL visible = NO;
        for (uint32_t y = 0; y < sh; y++) {
            uint32_t sy = (y * h) / sh;
            for (uint32_t x = 0; x < sw; x++) {
                uint32_t sx = (x * w) / sw;
                uint32_t p = pixels[sy*w+sx];
                if (p == 0xff00ff00 || p == 0xff000000 ||
                    !sx || !sy || sx + 1 == w || sy + 1 == h) p = 0;
                out[y*sw+x] = p;
                visible |= p != 0;
            }
        }
        if (!visible) return;
        // `scale` is the full DPI factor (backing × ScreenScale), so the bitmap
        // carries physical pixels. NSCursor/NSImage sizes and hotspots are in
        // logical points, which are physical pixels divided by the window's
        // backing scale; otherwise Retina displays render the cursor at 2× size.
        NSWindow *host_win = uo_metal_find_window();
        CGFloat backing = host_win ? (CGFloat)host_win.backingScaleFactor : 1.0;
        if (!(backing > 0.0)) backing = 1.0;
        if (!host_win) {
            NSScreen *screen = [NSScreen mainScreen];
            if (screen) {
                CGFloat sb = (CGFloat)screen.backingScaleFactor;
                if (sb > 0.0) backing = sb;
            }
        }
        CGFloat point_w = (CGFloat)sw / backing;
        CGFloat point_h = (CGFloat)sh / backing;
        if (point_w < 1.0) point_w = 1.0;
        if (point_h < 1.0) point_h = 1.0;
        NSPoint hot = NSMakePoint(
            (CGFloat)((int)(hot_src_x * scale)) / backing,
            (CGFloat)((int)(hot_src_y * scale)) / backing
        );
        NSImage *image = [[[NSImage alloc] initWithSize:NSMakeSize(point_w, point_h)] autorelease];
        [image addRepresentation:bitmap];
        NSCursor *cursor = [[NSCursor alloc] initWithImage:image hotSpot:hot];
        if (cursor) {
            [uo_cursors[slot] release];
            uo_cursors[slot] = cursor;
        }
    }
}

typedef struct UoTexEntry {
    uint64_t id;
    id<MTLTexture> tex;
    uint32_t width;
    uint32_t height;
} UoTexEntry;

typedef struct UoTexList {
    UoTexEntry *items;
    size_t len;
    size_t cap;
} UoTexList;

typedef struct UoVBufferSlot {
    id<MTLBuffer> buffer;
    size_t capacity;
    // Command buffer that last referenced this slot; retained until completion.
    id<MTLCommandBuffer> last_cmd;
} UoVBufferSlot;

typedef struct UoVBufferPool {
    UoVBufferSlot *slots;
    size_t len;
    size_t cap;
    // Current frame's active staging region, reset at BeginFrame.
    size_t arena_slot; // SIZE_MAX when no slot is active for this frame
    size_t arena_offset;
} UoVBufferPool;

#define UO_METAL_BACK_RING 3

typedef struct UoMetal {
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    id<MTLRenderPipelineState> pipelines[8]; // 0 alpha/nonpremult, 1 additive, 2 opaque, 3 multiply, 4 screenless, 5 normalhalf, 6 shadowblue, 7 screen
    // Rotating IOSurface-backed backbuffers. The native compositor samples a
    // frame asynchronously on its own command queue, so rendering the next frame
    // into the surface just handed to it makes the window flash between old/new
    // content. Each frame rotates to a different slot; the compositor can keep
    // reading slot N while frame N+1 writes slot N+1.
    id<MTLTexture> back_ring[UO_METAL_BACK_RING];
    IOSurfaceRef back_surfaces[UO_METAL_BACK_RING];
    uint32_t back_ring_count;
    uint32_t back_index;
    int back_ring_primed;
    uint32_t width;
    uint32_t height;
    uint32_t surface_stride;

    id<MTLTexture> active_target; // nil => backbuffer
    uint64_t active_rt_id;
    uint32_t target_w;
    uint32_t target_h;

    UoTexList textures;
    UoTexList targets;

    id<MTLCommandBuffer> cmd;
    id<MTLRenderCommandEncoder> enc;
    id<MTLCommandBuffer> last_committed;
    int frame_active;
    int has_frame;

    // Dynamic state (mirrors SoftwareBackend).
    int scissor_enabled;
    int sx, sy, sw, sh;
    uint32_t blend; // 0 alpha, 1 nonpremult, 2 additive, 3 opaque, 4 multiply, 5 screenless, 6 normalhalf, 7 shadowblue, 8 screen
    uint32_t filter_linear;
    uint32_t clamp_enabled;
    float brightlight;
    id<MTLTexture> hue_lut;

    uint8_t *presented;
    size_t presented_len;
    uint32_t presented_w;
    uint32_t presented_h;
    int presented_pending;
    int64_t last_error;

    // Reusable shared vertex-buffer pool with per-command-buffer completion tracking.
    UoVBufferPool vbuffers;

    // Native instrumentation counters exposed through uo_metal_* getters.
    uint64_t buffer_allocations;
    uint64_t buffer_reuses;
    uint64_t buffer_bytes_allocated;
    uint64_t draw_submissions;
    uint64_t draw_calls;
    uint64_t triangles;
    uint64_t encoded_bytes;
    uint64_t frame_encodes;
    uint64_t encode_start_ns;
    uint64_t last_encode_ns;
    uint64_t last_present_ns;

#if UO_METAL_HAS_SIGNPOSTS
    os_signpost_id_t frame_spid;
#endif
    int frame_sp_open;
} UoMetal;

static const char *UO_METAL_SHADER =
"#include <metal_stdlib>\n"
"using namespace metal;\n"
"struct DrawParams {\n"
"  float target_w; float target_h; float tex_w; float tex_h; float brightlight;\n"
"  uint shader_mode; uint linear_filter; uint clamp_enabled; uint has_lut;\n"
"};\n"
"struct VOut {\n"
"  float4 position [[position]];\n"
"  float2 uv;\n"
"  float3 normal;\n"
"  float hue;\n"
"  float alpha;\n"
"};\n"
"static inline float clamp_unit(float x) {\n"
"  if (!isfinite(x)) return 0.0;\n"
"  if (x < 0.0) return 0.0;\n"
"  if (x > 1.0) return 1.0;\n"
"  return x;\n"
"}\n"
"static inline float rem_euclid_f(float x, float y) {\n"
"  float r = x - y * floor(x / y);\n"
"  if (r < 0.0) r += y;\n"
"  if (r >= y) r -= y;\n"
"  return r;\n"
"}\n"
"static inline float qbyte(float v) {\n"
"  return floor(clamp_unit(v) * 255.0 + 0.5) / 255.0;\n"
"}\n"
"static inline float4 texel_read(texture2d<float, access::read> t, uint tw, uint th, int x, int y) {\n"
"  int cx = x < 0 ? 0 : (x >= (int)tw ? (int)tw - 1 : x);\n"
"  int cy = y < 0 ? 0 : (y >= (int)th ? (int)th - 1 : y);\n"
"  float4 c = t.read(uint2((uint)cx, (uint)cy));\n"
"  return float4(round(c.r * 255.0), round(c.g * 255.0), round(c.b * 255.0), round(c.a * 255.0)) / 255.0;\n"
"}\n"
"static inline float4 sample_tex(texture2d<float, access::read> t, uint tw, uint th, float u_in, float v_in, uint linear) {\n"
"  if (tw == 0 || th == 0) return float4(0.0);\n"
"  float u = clamp_unit(u_in);\n"
"  float v = clamp_unit(v_in);\n"
"  float w = (float)tw;\n"
"  float h = (float)th;\n"
"  if (linear == 0) {\n"
"    int x = (int)floor(u * w);\n"
"    int y = (int)floor(v * h);\n"
"    if (x >= (int)tw) x = (int)tw - 1;\n"
"    if (y >= (int)th) y = (int)th - 1;\n"
"    return texel_read(t, tw, th, x, y);\n"
"  }\n"
"  float fx = u * w - 0.5;\n"
"  float fy = v * h - 0.5;\n"
"  int x0 = (int)floor(fx);\n"
"  int y0 = (int)floor(fy);\n"
"  float tx = fx - (float)x0;\n"
"  float ty = fy - (float)y0;\n"
"  float4 c00 = texel_read(t, tw, th, x0, y0) * 255.0;\n"
"  float4 c10 = texel_read(t, tw, th, x0 + 1, y0) * 255.0;\n"
"  float4 c01 = texel_read(t, tw, th, x0, y0 + 1) * 255.0;\n"
"  float4 c11 = texel_read(t, tw, th, x0 + 1, y0 + 1) * 255.0;\n"
"  float4 top = c00 * (1.0 - tx) + c10 * tx;\n"
"  float4 bot = c01 * (1.0 - tx) + c11 * tx;\n"
"  float4 val = top * (1.0 - ty) + bot * ty;\n"
"  return floor(val + 0.5) / 255.0;\n"
"}\n"
"static inline float3 hue_sample(float hue_in, float gray, texture2d<float, access::read> lut, uint has_lut) {\n"
"  if (has_lut == 0) {\n"
"    float v = qbyte(gray);\n"
"    return float3(v);\n"
"  }\n"
"  float hue = isfinite(hue_in) ? hue_in : 0.0;\n"
"  float g = clamp_unit(gray);\n"
"  float hue_start = rem_euclid_f(hue, 16.0) / 16.0;\n"
"  float half_pixel = (1.0 / (16.0 * 32.0)) * 0.5;\n"
"  float col_w = 1.0 / 16.0;\n"
"  float lo = hue_start + half_pixel;\n"
"  float hi = hue_start + col_w - half_pixel;\n"
"  float x = hue_start + g / 16.0;\n"
"  if (x < lo) x = lo;\n"
"  if (x > hi) x = hi;\n"
"  float rows = 16384.0;\n"
"  float hue_mod = rem_euclid_f(hue, rows);\n"
"  float y = hue_mod / (rows - 1.0);\n"
"  float width = 512.0;\n"
"  int px = (int)floor(x * width);\n"
"  int py = (int)floor(y * 1024.0);\n"
"  if (px < 0) px = 0; if (px > 511) px = 511;\n"
"  if (py < 0) py = 0; if (py > 1023) py = 1023;\n"
"  float4 c = lut.read(uint2((uint)px, (uint)py));\n"
"  return float3(round(c.r * 255.0), round(c.g * 255.0), round(c.b * 255.0)) / 255.0;\n"
"}\n"
"static inline float light_factor(float nx, float ny, float nz, float brightlight) {\n"
"  float inv_light = 1.0 / sqrt(1.0 * 1.0 + 1.0 * 1.0);\n"
"  float len = sqrt(nx * nx + ny * ny + nz * nz);\n"
"  float dotv = 0.0;\n"
"  if (len > 0.0) {\n"
"    dotv = ((nx / len) * 0.0 + (ny / len) * 1.0 + (nz / len) * 1.0) * inv_light;\n"
"  }\n"
"  float base = max(dotv, 0.0) / 2.0 + 0.5;\n"
"  return base + (brightlight * (base - 0.85355339) - (base - 0.85355339));\n"
"}\n"
"constant uint UO_LIGHT_CURVES[6][32] = {\n"
"  {0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31},\n"
"  {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,2,3,4,6,8,10,12,14,16,18,20,22,24,26,28},\n"
"  {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,2,3,4,5,6,7,8},\n"
"  {0,1,2,4,6,8,11,14,17,20,23,26,29,30,31,31,31,31,31,31,31,31,31,31,31,31,31,31,31,31,31,31},\n"
"  {0,0,0,0,0,0,0,0,1,1,2,2,3,3,4,4,5,6,7,8,9,10,11,12,13,15,17,19,21,23,25,27},\n"
"  {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,5,10,15,20,25,30,30,18,18,18,18,18,18,18}\n"
"};\n"
"static inline float3 colored_light_rgb(float hue_in, float gray) {\n"
"  int raw = (int)floor(hue_in);\n"
"  int id = raw < 1 ? 1 : (raw > 63 ? 63 : raw);\n"
"  uint r = 255, g = 255, b = 255;\n"
"  uint cr = 0, cg = 0, cb = 0;\n"
"  if (id == 1) { r = 0; g = 255; b = 0; cg = 1; }\n"
"  else if (id == 2) { r = 127; g = 127; b = 255; }\n"
"  else if (id == 6) { r = 255; g = 0; b = 255; cb = 1; cr = 2; }\n"
"  else if (id == 10) { r = 63; g = 63; b = 255; }\n"
"  else if (id == 20) { r = 0; g = 255; b = 0; }\n"
"  else if (id == 30) { r = 255; g = 127; b = 0; cg = 3; cr = 3; }\n"
"  else if (id == 31) { r = 255; g = 127; b = 0; cg = 1; cr = 1; }\n"
"  else if (id == 32) { r = 255; g = 0; b = 255; }\n"
"  else if (id == 40) { r = 255; g = 0; b = 0; }\n"
"  else if (id == 50) { r = 255; g = 255; b = 0; }\n"
"  else if (id == 60) { r = 255; g = 255; b = 0; cr = 1; cg = 1; }\n"
"  else if (id == 61) { r = 255; g = 255; b = 0; cr = 4; cg = 4; }\n"
"  else if (id == 62) { cr = 4; cg = 4; cb = 4; }\n"
"  else if (id == 63) { cr = 5; cg = 5; cb = 5; }\n"
"  float samplev = clamp_unit(gray);\n"
"  int idx = (int)(samplev * 31.0 + 0.5);\n"
"  int k = idx < 0 ? 0 : (idx > 31 ? 31 : idx);\n"
"  uint cvr = UO_LIGHT_CURVES[cr][k];\n"
"  uint cvg = UO_LIGHT_CURVES[cg][k];\n"
"  uint cvb = UO_LIGHT_CURVES[cb][k];\n"
"  uint rr = (cvr * r) / 31;\n"
"  uint gg = (cvg * g) / 31;\n"
"  uint bb = (cvb * b) / 31;\n"
"  return float3((float)rr, (float)gg, (float)bb) / 255.0;\n"
"}\n"
"vertex VOut vmain(uint vid [[vertex_id]], const device float *verts [[buffer(0)]], constant DrawParams &p [[buffer(1)]]) {\n"
"  uint base = vid * 11u;\n"
"  float x = verts[base + 0u];\n"
"  float y = verts[base + 1u];\n"
"  VOut o;\n"
"  o.position = float4((x / p.target_w) * 2.0 - 1.0 - 0.5 / p.target_w, 1.0 - (y / p.target_h) * 2.0 + 0.5 / p.target_h, 0.0, 1.0);\n"
"  o.uv = float2(verts[base + 3u], verts[base + 4u]);\n"
"  o.normal = float3(verts[base + 5u], verts[base + 6u], verts[base + 7u]);\n"
"  o.hue = verts[base + 8u];\n"
"  o.alpha = verts[base + 10u];\n"
"  return o;\n"
"}\n"
"fragment float4 fmain(VOut in [[stage_in]], constant DrawParams &p [[buffer(0)]], texture2d<float, access::read> tex [[texture(0)]], texture2d<float, access::read> lut [[texture(1)]]) {\n"
"  uint tw = (uint)p.tex_w;\n"
"  uint th = (uint)p.tex_h;\n"
"  float4 sample = sample_tex(tex, tw, th, in.uv.x, in.uv.y, p.linear_filter);\n"
"  float r = sample.r;\n"
"  float g = sample.g;\n"
"  float b = sample.b;\n"
"  float sa = sample.a;\n"
"  float alpha = in.alpha;\n"
"  if (sa == 0.0 || alpha == 0.0) discard_fragment();\n"
"  uint shader = p.shader_mode;\n"
"  float hue = in.hue;\n"
"  bool is_gump = false;\n"
"  if (shader >= 20u) { shader -= 20u; is_gump = true; }\n"
"  if (is_gump && r < 0.02) hue = 0.0;\n"
"  if (shader == 1u || (shader == 2u && sample.r == sample.g && sample.g == sample.b)) {\n"
"    float3 rgb = hue_sample(hue, r, lut, p.has_lut);\n"
"    r = rgb.r; g = rgb.g; b = rgb.b;\n"
"  } else if (shader == 3u) {\n"
"    if (r > 0.04 || g > 0.04 || b > 0.04) {\n"
"      float3 rgb = hue_sample(hue, 1.0, lut, p.has_lut);\n"
"      r = rgb.r; g = rgb.g; b = rgb.b;\n"
"    }\n"
"  } else if (shader == 4u) {\n"
"    float3 rgb = hue_sample(hue, 1.0, lut, p.has_lut);\n"
"    r = rgb.r; g = rgb.g; b = rgb.b;\n"
"  } else if (shader == 5u) {\n"
"    float light = light_factor(in.normal.x, in.normal.y, in.normal.z, p.brightlight);\n"
"    r *= light; g *= light; b *= light;\n"
"  } else if (shader == 6u) {\n"
"    float3 rgb = hue_sample(hue, r, lut, p.has_lut);\n"
"    float light = light_factor(in.normal.x, in.normal.y, in.normal.z, p.brightlight);\n"
"    r = rgb.r * light; g = rgb.g * light; b = rgb.b * light;\n"
"  } else if (shader == 7u) {\n"
"    alpha = 1.0 - r * 1.5;\n"
"    r = 0.0; g = 0.0; b = 0.0;\n"
"  } else if (shader == 8u) {\n"
"    alpha = 0.4;\n"
"    r = 0.0; g = 0.0; b = 0.0;\n"
"  } else if (shader == 9u) {\n"
"    float3 rgb = colored_light_rgb(hue, r);\n"
"    r = rgb.r; g = rgb.g; b = rgb.b;\n"
"  } else if (shader == 10u) {\n"
"    float3 rgb = hue_sample(hue, g, lut, p.has_lut);\n"
"    r = rgb.r; g = rgb.g; b = rgb.b;\n"
"  }\n"
"  alpha = clamp_unit(alpha);\n"
"  float out_a = clamp_unit(sa * alpha);\n"
"  float qa = qbyte(out_a);\n"
"  if (qa == 0.0) discard_fragment();\n"
"  return float4(qbyte(r), qbyte(g), qbyte(b), qa);\n"
"}\n";

typedef struct UoDrawParams {
    float target_w;
    float target_h;
    float tex_w;
    float tex_h;
    float brightlight;
    uint32_t shader_mode;
    uint32_t linear_filter;
    uint32_t clamp_enabled;
    uint32_t has_lut;
} UoDrawParams;

static void uo_set_error(UoMetal *m, int64_t code) {
    if (m) m->last_error = code;
}

static UoTexEntry *uo_list_find(UoTexList *l, uint64_t tid) {
    for (size_t i = 0; i < l->len; i++) {
        if (l->items[i].id == tid) return &l->items[i];
    }
    return NULL;
}

static int uo_list_add(UoTexList *l, uint64_t tid, id<MTLTexture> tex, uint32_t w, uint32_t h) {
    if (uo_list_find(l, tid)) return 0;
    if (l->len == l->cap) {
        size_t ncap = l->cap ? l->cap * 2 : 8;
        UoTexEntry *ni = (UoTexEntry *)realloc(l->items, ncap * sizeof(UoTexEntry));
        if (!ni) return 0;
        l->items = ni;
        l->cap = ncap;
    }
    l->items[l->len].id = tid;
    l->items[l->len].tex = tex;
    l->items[l->len].width = w;
    l->items[l->len].height = h;
    l->len++;
    return 1;
}

static int uo_list_remove(UoTexList *l, uint64_t tid) {
    for (size_t i = 0; i < l->len; i++) {
        if (l->items[i].id == tid) {
            [l->items[i].tex release];
            for (size_t j = i + 1; j < l->len; j++) l->items[j - 1] = l->items[j];
            l->len--;
            return 1;
        }
    }
    return 0;
}

static void uo_list_clear(UoTexList *l) {
    for (size_t i = 0; i < l->len; i++) [l->items[i].tex release];
    free(l->items);
    l->items = NULL;
    l->len = 0;
    l->cap = 0;
}

static uint64_t uo_now_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0u;
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static size_t uo_align_up(size_t value, size_t alignment) {
    return (value + alignment - 1u) & ~(alignment - 1u);
}

typedef struct UoSignpostSpan {
    int active;
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log;
    os_signpost_id_t id;
#endif
} UoSignpostSpan;

#if UO_METAL_HAS_SIGNPOSTS
static os_log_t uo_sp_log(void) {
    static os_log_t log = NULL;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        log = os_log_create("com.blooduo.metal", "render");
    });
    return log;
}
#endif

static void uo_sp_frame_begin(UoMetal *m, uint32_t w, uint32_t h) {
    m->frame_sp_open = 0;
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log = uo_sp_log();
    if (!os_signpost_enabled(log)) return;
    os_signpost_id_t sid = os_signpost_id_generate(log);
    if (sid == OS_SIGNPOST_ID_NULL || sid == OS_SIGNPOST_ID_INVALID) return;
    m->frame_spid = sid;
    m->frame_sp_open = 1;
    os_signpost_interval_begin(log, sid, "frame-encode", "width=%u height=%u", w, h);
#else
    (void)m; (void)w; (void)h;
#endif
}

static void uo_sp_frame_end(UoMetal *m) {
    if (!m->frame_sp_open) return;
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log = uo_sp_log();
    os_signpost_interval_end(log, m->frame_spid, "frame-encode");
#endif
    m->frame_sp_open = 0;
}

static void uo_sp_present_begin(UoSignpostSpan *span, uint32_t w, uint32_t h) {
    span->active = 0;
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log = uo_sp_log();
    if (!os_signpost_enabled(log)) return;
    os_signpost_id_t sid = os_signpost_id_generate(log);
    if (sid == OS_SIGNPOST_ID_NULL || sid == OS_SIGNPOST_ID_INVALID) return;
    span->log = log;
    span->id = sid;
    span->active = 1;
    os_signpost_interval_begin(log, sid, "present", "width=%u height=%u", w, h);
#else
    (void)span; (void)w; (void)h;
#endif
}

static void uo_sp_present_end(UoSignpostSpan *span) {
#if UO_METAL_HAS_SIGNPOSTS
    if (span->active) {
        os_signpost_interval_end(span->log, span->id, "present");
        span->active = 0;
    }
#else
    (void)span;
#endif
}

static void uo_sp_readback_begin(UoSignpostSpan *span, uint32_t w, uint32_t h) {
    span->active = 0;
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log = uo_sp_log();
    if (!os_signpost_enabled(log)) return;
    os_signpost_id_t sid = os_signpost_id_generate(log);
    if (sid == OS_SIGNPOST_ID_NULL || sid == OS_SIGNPOST_ID_INVALID) return;
    span->log = log;
    span->id = sid;
    span->active = 1;
    os_signpost_interval_begin(log, sid, "readback", "width=%u height=%u", w, h);
#else
    (void)span; (void)w; (void)h;
#endif
}

static void uo_sp_readback_end(UoSignpostSpan *span) {
#if UO_METAL_HAS_SIGNPOSTS
    if (span->active) {
        os_signpost_interval_end(span->log, span->id, "readback");
        span->active = 0;
    }
#else
    (void)span;
#endif
}

static void uo_sp_draw_event(UoMetal *m, uint64_t triangles, uint64_t draws, size_t bytes) {
#if UO_METAL_HAS_SIGNPOSTS
    os_log_t log = uo_sp_log();
    if (!os_signpost_enabled(log)) return;
    os_signpost_id_t sid = os_signpost_id_make_with_pointer(log, (const void *)m);
    if (sid == OS_SIGNPOST_ID_NULL || sid == OS_SIGNPOST_ID_INVALID) return;
    os_signpost_event_emit(log, sid, "draw", "triangles=%llu draws=%llu bytes=%zu",
        (unsigned long long)triangles, (unsigned long long)draws, bytes);
#else
    (void)m; (void)triangles; (void)draws; (void)bytes;
#endif
}

static void uo_vbuf_pool_clear(UoVBufferPool *p) {
    if (!p) return;
    for (size_t i = 0; i < p->len; i++) {
        if (p->slots[i].last_cmd) { [p->slots[i].last_cmd release]; p->slots[i].last_cmd = nil; }
        if (p->slots[i].buffer) { [p->slots[i].buffer release]; p->slots[i].buffer = nil; }
    }
    free(p->slots);
    p->slots = NULL;
    p->len = 0;
    p->cap = 0;
    p->arena_slot = SIZE_MAX;
    p->arena_offset = 0;
}

static int uo_vbuf_slot_reusable(UoVBufferSlot *s) {
    if (!s || !s->buffer) return 0;
    if (!s->last_cmd) return 1;
    MTLCommandBufferStatus st = [s->last_cmd status];
    return st == MTLCommandBufferStatusCompleted || st == MTLCommandBufferStatusError;
}

static int uo_vbuf_pool_append(UoMetal *m, id<MTLBuffer> buf, size_t capacity) {
    UoVBufferPool *p = &m->vbuffers;
    if (p->len == p->cap) {
        size_t ncap = p->cap ? p->cap * 2u : 4u;
        UoVBufferSlot *ns = (UoVBufferSlot *)realloc(p->slots, ncap * sizeof(UoVBufferSlot));
        if (!ns) return 0;
        p->slots = ns;
        p->cap = ncap;
    }
    UoVBufferSlot *slot = &p->slots[p->len];
    slot->buffer = buf; // takes ownership of the +1 from newBufferWithLength
    slot->capacity = capacity;
    slot->last_cmd = nil;
    p->len++;
    return 1;
}

// Reserves `bytes` in the current frame arena (or a completed pooled slot),
// returning the slot index and aligned byte offset. Reused storage is only
// taken from slots whose last command buffer has completed.
static int uo_vbuf_acquire(UoMetal *m, size_t bytes, size_t *out_slot, size_t *out_offset) {
    if (!m || !out_slot || !out_offset || bytes == 0u) return 0;
    if (!m->cmd) return 0;
    UoVBufferPool *p = &m->vbuffers;
    const size_t align = 256u;

    if (p->arena_slot != SIZE_MAX && p->arena_slot < p->len) {
        size_t off = uo_align_up(p->arena_offset, align);
        UoVBufferSlot *s = &p->slots[p->arena_slot];
        if (off <= s->capacity && bytes <= s->capacity - off) {
            p->arena_offset = off + bytes;
            *out_slot = p->arena_slot;
            *out_offset = off;
            m->buffer_reuses += 1u;
            return 1;
        }
    }

    size_t best = SIZE_MAX;
    for (size_t i = 0; i < p->len; i++) {
        UoVBufferSlot *s = &p->slots[i];
        if (!uo_vbuf_slot_reusable(s)) continue;
        if (s->capacity < bytes) continue;
        if (best == SIZE_MAX || s->capacity < p->slots[best].capacity) best = i;
    }

    int allocated = 0;
    size_t slot = best;
    if (slot == SIZE_MAX) {
        const size_t min_capacity = 64u * 1024u;
        size_t capacity = bytes > min_capacity ? bytes : min_capacity;
        capacity = uo_align_up(capacity, 4096u);
        id<MTLBuffer> buf = [m->device newBufferWithLength:capacity options:MTLResourceStorageModeShared];
        if (!buf) return 0;
        if (!uo_vbuf_pool_append(m, buf, capacity)) {
            [buf release];
            return 0;
        }
        slot = p->len - 1u;
        allocated = 1;
    }

    UoVBufferSlot *s = &p->slots[slot];
    if (s->last_cmd != m->cmd) {
        if (s->last_cmd) [s->last_cmd release];
        s->last_cmd = [m->cmd retain];
    }
    p->arena_slot = slot;
    p->arena_offset = bytes;
    *out_slot = slot;
    *out_offset = 0u;
    if (allocated) {
        m->buffer_allocations += 1u;
        m->buffer_bytes_allocated += (uint64_t)s->capacity;
    } else {
        m->buffer_reuses += 1u;
    }
    return 1;
}

static void uo_end_encoder(UoMetal *m) {
    if (m->enc) {
        [m->enc endEncoding];
        [m->enc release];
        m->enc = nil;
    }
}

static id<MTLTexture> uo_make_rgba_texture(UoMetal *m, uint32_t w, uint32_t h, BOOL render_target) {
    MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:w height:h mipmapped:NO];
    td.usage = MTLTextureUsageShaderRead | (render_target ? MTLTextureUsageRenderTarget : 0);
    td.storageMode = MTLStorageModeShared;
    return [m->device newTextureWithDescriptor:td];
}

static id<MTLTexture> uo_back_texture(UoMetal *m) {
    if (!m || m->back_ring_count == 0u) return nil;
    return m->back_ring[m->back_index % m->back_ring_count];
}

static IOSurfaceRef uo_back_surface_ref(UoMetal *m) {
    if (!m || m->back_ring_count == 0u) return NULL;
    return m->back_surfaces[m->back_index % m->back_ring_count];
}

static void uo_release_backbuffers(UoMetal *m) {
    if (!m) return;
    for (uint32_t i = 0; i < UO_METAL_BACK_RING; i++) {
        if (m->back_ring[i]) { [m->back_ring[i] release]; m->back_ring[i] = nil; }
        if (m->back_surfaces[i]) { CFRelease(m->back_surfaces[i]); m->back_surfaces[i] = NULL; }
    }
    m->back_ring_count = 0u;
    m->back_index = 0u;
    m->back_ring_primed = 0;
}

static int uo_create_backbuffer(UoMetal *m, uint32_t w, uint32_t h) {
    if (w == 0 || h == 0) return 0;
    if (uo_back_texture(m) && m->width == w && m->height == h) return 1;
    uo_end_encoder(m);
    uo_release_backbuffers(m);

    uint32_t stride = ((w * 4u) + 63u) & ~63u;
    NSDictionary *props = @{
        (id)kIOSurfaceWidth: @(w),
        (id)kIOSurfaceHeight: @(h),
        (id)kIOSurfaceBytesPerElement: @(4),
        (id)kIOSurfaceBytesPerRow: @(stride),
        (id)kIOSurfacePixelFormat: @(kCVPixelFormatType_32RGBA),
    };
    uint32_t made = 0u;
    for (uint32_t i = 0; i < UO_METAL_BACK_RING; i++) {
        IOSurfaceRef surf = IOSurfaceCreate((__bridge CFDictionaryRef)props);
        if (!surf) break;
        MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:w height:h mipmapped:NO];
        td.usage = MTLTextureUsageShaderRead | MTLTextureUsageRenderTarget;
        td.storageMode = MTLStorageModeShared;
        id<MTLTexture> tex = [m->device newTextureWithDescriptor:td iosurface:surf plane:0];
        if (!tex) {
            CFRelease(surf);
            break;
        }
        m->back_surfaces[i] = surf;
        m->back_ring[i] = tex;
        made += 1u;
    }
    if (made > 0u) {
        m->back_ring_count = made;
        m->back_index = 0u;
        m->back_ring_primed = 0;
        m->surface_stride = stride;
    } else {
        id<MTLTexture> tex = uo_make_rgba_texture(m, w, h, YES);
        if (tex) {
            m->back_ring[0] = tex;
            m->back_ring_count = 1u;
            m->back_index = 0u;
            m->back_ring_primed = 0;
            m->surface_stride = w * 4u;
        }
    }
    if (!uo_back_texture(m)) {
        m->width = 0;
        m->height = 0;
        return 0;
    }
    m->width = w;
    m->height = h;
    return 1;
}

static int uo_pipeline_ensure(UoMetal *m) {
    if (m->pipelines[0] && m->pipelines[1] && m->pipelines[2] && m->pipelines[3]
        && m->pipelines[4] && m->pipelines[5] && m->pipelines[6] && m->pipelines[7]) return 1;
    NSError *err = nil;
    NSString *src = [NSString stringWithUTF8String:UO_METAL_SHADER];
    id<MTLLibrary> lib = [m->device newLibraryWithSource:src options:nil error:&err];
    if (!lib) {
        m->last_error = err ? (int64_t)err.code : -100;
        return 0;
    }
    id<MTLFunction> vfn = [lib newFunctionWithName:@"vmain"];
    id<MTLFunction> ffn = [lib newFunctionWithName:@"fmain"];
    if (!vfn || !ffn) {
        [lib release];
        return 0;
    }
    for (int mode = 0; mode < 8; mode++) {
        MTLRenderPipelineDescriptor *pd = [MTLRenderPipelineDescriptor new];
        pd.vertexFunction = vfn;
        pd.fragmentFunction = ffn;
        pd.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
        if (mode == 0) {
            // AlphaBlend / NonPremultiplied (straight-alpha over).
            pd.colorAttachments[0].blendingEnabled = YES;
            pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorSourceAlpha;
            pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
            pd.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
            pd.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorOne;
            pd.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
            pd.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
        } else if (mode == 1) {
            // Additive: dst + src * srcA.
            pd.colorAttachments[0].blendingEnabled = YES;
            pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorSourceAlpha;
            pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOne;
            pd.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
            pd.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorOne;
            pd.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorOne;
            pd.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
        } else if (mode == 2) {
            pd.colorAttachments[0].blendingEnabled = NO;
        } else {
            pd.colorAttachments[0].blendingEnabled = YES;
            pd.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorOne;
            pd.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorZero;
            pd.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
            pd.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
            if (mode == 3) {
                // Multiply: dst * src.
                pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorZero;
                pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorSourceColor;
            } else if (mode == 4) {
                // ScreenLess: dst * src + dst * (1 - srcA).
                pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorDestinationColor;
                pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
            } else if (mode == 5) {
                // NormalHalf: dst * src + src * dst.
                pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorDestinationColor;
                pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorSourceColor;
            } else if (mode == 6) {
                // ShadowBlue: reverse-subtract with src / inverse-src factors.
                pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorSourceColor;
                pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceColor;
                pd.colorAttachments[0].rgbBlendOperation = MTLBlendOperationReverseSubtract;
            } else {
                // Screen/ScreenMore: One/One RGB add, source alpha kept.
                pd.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorOne;
                pd.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOne;
            }
        }
        NSError *perr = nil;
        m->pipelines[mode] = [m->device newRenderPipelineStateWithDescriptor:pd error:&perr];
        [pd release];
        if (!m->pipelines[mode]) {
            m->last_error = perr ? (int64_t)perr.code : -101;
            [vfn release];
            [ffn release];
            [lib release];
            return 0;
        }
    }
    [vfn release];
    [ffn release];
    [lib release];
    return 1;
}

static int uo_blend_mode_slot(uint32_t blend) {
    if (blend == 2u) return 1;
    if (blend == 3u) return 2;
    if (blend == 4u) return 3;
    if (blend == 5u) return 4;
    if (blend == 6u) return 5;
    if (blend == 7u) return 6;
    if (blend == 8u) return 7;
    return 0;
}

static void uo_apply_scissor(UoMetal *m) {
    if (!m->enc) return;
    NSUInteger tw = m->target_w;
    NSUInteger th = m->target_h;
    int x = 0, y = 0, w = (int)tw, h = (int)th;
    if (m->scissor_enabled) {
        x = m->sx; y = m->sy; w = m->sw; h = m->sh;
    }
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > (int)tw) w = (int)tw - x;
    if (y + h > (int)th) h = (int)th - y;
    if (w < 0) w = 0;
    if (h < 0) h = 0;
    MTLScissorRect r;
    r.x = (NSUInteger)x;
    r.y = (NSUInteger)y;
    r.width = (NSUInteger)w;
    r.height = (NSUInteger)h;
    [m->enc setScissorRect:r];
}

static void uo_ensure_encoder(UoMetal *m) {
    if (m->enc) return;
    id<MTLTexture> target = m->active_target ? m->active_target : uo_back_texture(m);
    MTLRenderPassDescriptor *rpd = [MTLRenderPassDescriptor renderPassDescriptor];
    rpd.colorAttachments[0].texture = target;
    rpd.colorAttachments[0].loadAction = MTLLoadActionLoad;
    rpd.colorAttachments[0].storeAction = MTLStoreActionStore;
    m->enc = [[m->cmd renderCommandEncoderWithDescriptor:rpd] retain];
    if (!m->enc) return;
    MTLViewport vp;
    vp.originX = 0.0;
    vp.originY = 0.0;
    vp.width = (double)m->target_w;
    vp.height = (double)m->target_h;
    vp.znear = 0.0;
    vp.zfar = 1.0;
    [m->enc setViewport:vp];
    [m->enc setCullMode:MTLCullModeNone];
    [m->enc setFrontFacingWinding:MTLWindingClockwise];
    uo_apply_scissor(m);
}

// Full-target clear (ignores scissor, like SoftwareBackend.Clear/BeginFrame).
static void uo_issue_clear(UoMetal *m, uint8_t r, uint8_t g, uint8_t b, uint8_t a) {
    if (!m->cmd) return;
    uo_end_encoder(m);
    id<MTLTexture> target = m->active_target ? m->active_target : uo_back_texture(m);
    if (!target) return;
    MTLRenderPassDescriptor *rpd = [MTLRenderPassDescriptor renderPassDescriptor];
    rpd.colorAttachments[0].texture = target;
    rpd.colorAttachments[0].loadAction = MTLLoadActionClear;
    rpd.colorAttachments[0].storeAction = MTLStoreActionStore;
    rpd.colorAttachments[0].clearColor = MTLClearColorMake(r / 255.0, g / 255.0, b / 255.0, a / 255.0);
    id<MTLRenderCommandEncoder> e = [m->cmd renderCommandEncoderWithDescriptor:rpd];
    if (e) [e endEncoding];
}

static void uo_commit_current(UoMetal *m) {
    uo_end_encoder(m);
    if (m->cmd) {
        [m->cmd commit];
        if (m->last_committed) [m->last_committed release];
        m->last_committed = m->cmd; // transfer ownership of +1 from commandBuffer
        m->cmd = nil;
    }
}

static uint64_t uo_metal_create_internal(uint32_t width, uint32_t height) {
    @autoreleasepool {
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        if (!dev) return 0;
        UoMetal *m = (UoMetal *)calloc(1, sizeof(UoMetal));
        if (!m) return 0;
        m->device = [dev retain];
        m->queue = [[dev newCommandQueue] retain];
        if (!m->queue) {
            [m->device release];
            free(m);
            return 0;
        }
        m->brightlight = 1.0f;
        m->clamp_enabled = 1u;
        m->blend = 0u;
        m->vbuffers.arena_slot = SIZE_MAX;
        if (!uo_pipeline_ensure(m)) {
            [m->queue release];
            [m->device release];
            free(m);
            return 0;
        }
        if (!uo_create_backbuffer(m, width ? width : 1u, height ? height : 1u)) {
            [m->queue release];
            [m->device release];
            free(m);
            return 0;
        }
        return (uint64_t)(uintptr_t)m;
    }
}

// ---------------------------------------------------------------------------
// C ABI (uo_metal_*)
// ---------------------------------------------------------------------------

uint64_t uo_metal_available(void) {
    @autoreleasepool {
        return MTLCreateSystemDefaultDevice() != nil ? 1u : 0u;
    }
}

uint64_t uo_metal_create(uint32_t width, uint32_t height) {
    return uo_metal_create_internal(width, height);
}

void uo_metal_destroy(uint64_t handle) {
    @autoreleasepool {
        UoMetal *m = (UoMetal *)(uintptr_t)handle;
        if (!m) return;
        uo_sp_frame_end(m);
        uo_end_encoder(m);
        if (m->cmd) { [m->cmd release]; m->cmd = nil; }
        if (m->last_committed) {
            [m->last_committed waitUntilCompleted];
            [m->last_committed release];
            m->last_committed = nil;
        }
        uo_vbuf_pool_clear(&m->vbuffers);
        uo_list_clear(&m->textures);
        uo_list_clear(&m->targets);
        if (m->hue_lut) { [m->hue_lut release]; m->hue_lut = nil; }
        uo_release_backbuffers(m);
        for (int i = 0; i < 8; i++) {
            if (m->pipelines[i]) { [m->pipelines[i] release]; m->pipelines[i] = nil; }
        }
        if (m->queue) { [m->queue release]; m->queue = nil; }
        if (m->device) { [m->device release]; m->device = nil; }
        free(m->presented);
        free(m);
    }
}

int64_t uo_metal_last_error(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->last_error : -1;
}

int64_t uo_metal_resize(uint64_t handle, uint32_t width, uint32_t height) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || width == 0 || height == 0) return 0;
    if (m->frame_active) return 0;
    return uo_create_backbuffer(m, width, height) ? 1 : 0;
}

uint32_t uo_metal_width(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->width : 0u;
}

uint32_t uo_metal_height(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->height : 0u;
}

uint64_t uo_metal_iosurface(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? (uint64_t)(uintptr_t)uo_back_surface_ref(m) : 0u;
}

int64_t uo_metal_set_hue_lut(uint64_t handle, const uint8_t *rgba, size_t len) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m) return 0;
    const size_t expected = 16u * 32u * 1024u * 4u;
    if (len != expected || !rgba) return 0;
    id<MTLTexture> tex = nil;
    @autoreleasepool {
        MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:512 height:1024 mipmapped:NO];
        td.usage = MTLTextureUsageShaderRead;
        td.storageMode = MTLStorageModeShared;
        tex = [m->device newTextureWithDescriptor:td];
        if (!tex) return 0;
        [tex replaceRegion:MTLRegionMake2D(0, 0, 512, 1024) mipmapLevel:0 withBytes:rgba bytesPerRow:512u * 4u];
    }
    if (m->hue_lut) [m->hue_lut release];
    m->hue_lut = tex;
    return 1;
}

void uo_metal_set_brightlight(uint64_t handle, float value) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m) return;
    if (!isfinite(value)) value = 0.0f;
    if (value < 0.0f) value = 0.0f;
    m->brightlight = value;
}

int64_t uo_metal_begin_frame(uint64_t handle, uint32_t width, uint32_t height, uint32_t rgba_packed) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || width == 0 || height == 0 || m->frame_active) return 0;
    @autoreleasepool {
        if (!uo_create_backbuffer(m, width, height)) return 0;
        if (m->back_ring_count > 1u) {
            if (m->back_ring_primed) {
                m->back_index = (m->back_index + 1u) % m->back_ring_count;
            } else {
                m->back_ring_primed = 1;
            }
        }
        if (m->cmd) { [m->cmd release]; m->cmd = nil; }
        m->cmd = [[m->queue commandBuffer] retain];
        if (!m->cmd) return 0;
        m->frame_active = 1;
        m->has_frame = 1;
        m->active_target = nil;
        m->active_rt_id = 0;
        m->target_w = width;
        m->target_h = height;
        m->scissor_enabled = 0;
        m->sx = m->sy = m->sw = m->sh = 0;
        m->blend = 0u;
        m->filter_linear = 0u;
        m->clamp_enabled = 1u;
        m->vbuffers.arena_slot = SIZE_MAX;
        m->vbuffers.arena_offset = 0u;
        m->frame_encodes += 1u;
        m->encode_start_ns = uo_now_ns();
        uo_sp_frame_begin(m, width, height);
        uint8_t r = (uint8_t)((rgba_packed >> 24) & 255u);
        uint8_t g = (uint8_t)((rgba_packed >> 16) & 255u);
        uint8_t b = (uint8_t)((rgba_packed >> 8) & 255u);
        uint8_t a = (uint8_t)(rgba_packed & 255u);
        uo_issue_clear(m, r, g, b, a);
    }
    return 1;
}

int64_t uo_metal_end_frame(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active) return 0;
    uo_commit_current(m);
    uint64_t now = uo_now_ns();
    m->last_encode_ns = now >= m->encode_start_ns ? now - m->encode_start_ns : 0u;
    uo_sp_frame_end(m);
    m->frame_active = 0;
    return 1;
}

static int uo_read_texture_rgba(UoMetal *m, id<MTLTexture> tex, uint32_t w, uint32_t h, uint8_t *out) {
    if (!m || !tex || !out) return 0;
    UoSignpostSpan span;
    uo_sp_readback_begin(&span, w, h);
    if (m->last_committed) {
        [m->last_committed waitUntilCompleted];
    }
    if (m->cmd) {
        // Encode a no-op commit so pending draws are visible.
        uo_commit_current(m);
        if (m->last_committed) [m->last_committed waitUntilCompleted];
    }
    [tex getBytes:out bytesPerRow:(NSUInteger)w * 4u fromRegion:MTLRegionMake2D(0, 0, w, h) mipmapLevel:0];
    uo_sp_readback_end(&span);
    return 1;
}

int64_t uo_metal_present(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || m->frame_active || !m->has_frame || !uo_back_texture(m)) return 0;
    // Window presentation only needs the IOSurface texture updated on the GPU;
    // defer the CPU readback until presented_copy/read_pixels is actually asked.
    uint32_t w = m->width;
    uint32_t h = m->height;
    uint64_t start_ns = uo_now_ns();
    UoSignpostSpan span;
    uo_sp_present_begin(&span, w, h);
    // The IOSurface is handed to the window compositor on another command queue.
    // Wait for this backend's submitted frame so the compositor never samples a
    // half-written or stale world/UI surface (which shows up as whole-frame flashes).
    if (m->last_committed) [m->last_committed waitUntilCompleted];
    size_t len = (size_t)w * (size_t)h * 4u;
    if (m->presented_len < len) {
        uint8_t *buf = (uint8_t *)realloc(m->presented, len);
        if (!buf) {
            uint64_t now = uo_now_ns();
            m->last_present_ns = now >= start_ns ? now - start_ns : 0u;
            uo_sp_present_end(&span);
            return 0;
        }
        m->presented = buf;
    }
    m->presented_len = len;
    m->presented_w = w;
    m->presented_h = h;
    m->presented_pending = 1;
    uint64_t end_ns = uo_now_ns();
    m->last_present_ns = end_ns >= start_ns ? end_ns - start_ns : 0u;
    uo_sp_present_end(&span);
    return 1;
}

uint32_t uo_metal_presented_width(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return (m && m->presented) ? m->presented_w : 0u;
}

uint32_t uo_metal_presented_height(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return (m && m->presented) ? m->presented_h : 0u;
}

int64_t uo_metal_presented_copy(uint64_t handle, uint8_t *out, size_t len) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->presented || !out) return 0;
    if (len < m->presented_len) return 0;
    if (m->presented_pending) {
        if (!uo_read_texture_rgba(m, uo_back_texture(m), m->width, m->height, m->presented)) return 0;
        m->presented_pending = 0;
    }
    memcpy(out, m->presented, m->presented_len);
    return (int64_t)m->presented_len;
}

int64_t uo_metal_read_pixels(uint64_t handle, uint8_t *out, size_t len) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !uo_back_texture(m) || !out) return 0;
    size_t need = (size_t)m->width * (size_t)m->height * 4u;
    if (len < need) return 0;
    return uo_read_texture_rgba(m, uo_back_texture(m), m->width, m->height, out) ? (int64_t)need : 0;
}

int64_t uo_metal_set_render_target(uint64_t handle, uint64_t rt_id) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active) return 0;
    if (rt_id == 0) {
        uo_end_encoder(m);
        m->active_target = nil;
        m->active_rt_id = 0;
        m->target_w = m->width;
        m->target_h = m->height;
        m->scissor_enabled = 0;
        return 1;
    }
    UoTexEntry *e = uo_list_find(&m->targets, rt_id);
    if (!e) return 0;
    uo_end_encoder(m);
    m->active_target = e->tex;
    m->active_rt_id = rt_id;
    m->target_w = e->width;
    m->target_h = e->height;
    m->scissor_enabled = 0;
    return 1;
}

int64_t uo_metal_set_viewport(uint64_t handle, int32_t x, int32_t y, int32_t w, int32_t h) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active) return 0;
    (void)x; (void)y; (void)w; (void)h;
    return 1;
}

int64_t uo_metal_clear(uint64_t handle, uint32_t rgba_packed) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active) return 0;
    uint8_t r = (uint8_t)((rgba_packed >> 24) & 255u);
    uint8_t g = (uint8_t)((rgba_packed >> 16) & 255u);
    uint8_t b = (uint8_t)((rgba_packed >> 8) & 255u);
    uint8_t a = (uint8_t)(rgba_packed & 255u);
    uo_issue_clear(m, r, g, b, a);
    return 1;
}

int64_t uo_metal_set_scissor(uint64_t handle, uint64_t enabled, int32_t x, int32_t y, int32_t w, int32_t h) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active) return 0;
    m->scissor_enabled = enabled ? 1 : 0;
    m->sx = x; m->sy = y; m->sw = w; m->sh = h;
    if (m->enc) uo_apply_scissor(m);
    return 1;
}

void uo_metal_set_blend(uint64_t handle, uint32_t mode) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m) return;
    m->blend = mode;
}

void uo_metal_set_sampler(uint64_t handle, uint32_t filter_linear, uint32_t clamp_enabled) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m) return;
    m->filter_linear = filter_linear ? 1u : 0u;
    m->clamp_enabled = clamp_enabled ? 1u : 0u;
}

static id<MTLTexture> uo_resolve_source(UoMetal *m, uint64_t source_kind, uint64_t source_id, uint32_t *w, uint32_t *h) {
    UoTexEntry *e = NULL;
    if (source_kind == 1u) {
        e = uo_list_find(&m->targets, source_id);
    } else {
        e = uo_list_find(&m->textures, source_id);
    }
    if (!e) return nil;
    *w = e->width;
    *h = e->height;
    return e->tex;
}

int64_t uo_metal_create_texture(uint64_t handle, uint64_t tid, uint32_t width, uint32_t height, const uint8_t *pixels, size_t len) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || tid == 0 || width == 0 || height == 0 || !pixels) return 0;
    if (len != (size_t)width * (size_t)height * 4u) return 0;
    if (uo_list_find(&m->textures, tid)) return 0;
    @autoreleasepool {
        id<MTLTexture> tex = uo_make_rgba_texture(m, width, height, NO);
        if (!tex) return 0;
        [tex replaceRegion:MTLRegionMake2D(0, 0, width, height) mipmapLevel:0 withBytes:pixels bytesPerRow:(NSUInteger)width * 4u];
        int ok = uo_list_add(&m->textures, tid, tex, width, height);
        if (!ok) [tex release];
        return ok ? 1 : 0;
    }
}

int64_t uo_metal_update_texture(uint64_t handle, uint64_t tid, uint32_t x, uint32_t y, uint32_t width, uint32_t height, const uint8_t *pixels, size_t len) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || tid == 0 || width == 0 || height == 0 || !pixels) return 0;
    if (len != (size_t)width * (size_t)height * 4u) return 0;
    UoTexEntry *e = uo_list_find(&m->textures, tid);
    if (!e) return 0;
    if ((uint64_t)x + (uint64_t)width > (uint64_t)e->width || (uint64_t)y + (uint64_t)height > (uint64_t)e->height) return 0;
    @autoreleasepool {
        [e->tex replaceRegion:MTLRegionMake2D(x, y, width, height) mipmapLevel:0 withBytes:pixels bytesPerRow:(NSUInteger)width * 4u];
    }
    return 1;
}

int64_t uo_metal_destroy_texture(uint64_t handle, uint64_t tid) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || tid == 0) return 0;
    return uo_list_remove(&m->textures, tid) ? 1 : 0;
}

int64_t uo_metal_create_render_target(uint64_t handle, uint64_t tid, uint32_t width, uint32_t height) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || tid == 0 || width == 0 || height == 0) return 0;
    if (uo_list_find(&m->targets, tid)) return 0;
    @autoreleasepool {
        id<MTLTexture> tex = uo_make_rgba_texture(m, width, height, YES);
        if (!tex) return 0;
        size_t len = (size_t)width * (size_t)height * 4u;
        uint8_t *zeros = (uint8_t *)calloc(1, len);
        if (zeros) {
            [tex replaceRegion:MTLRegionMake2D(0, 0, width, height) mipmapLevel:0 withBytes:zeros bytesPerRow:(NSUInteger)width * 4u];
            free(zeros);
        }
        int ok = uo_list_add(&m->targets, tid, tex, width, height);
        if (!ok) [tex release];
        return ok ? 1 : 0;
    }
}

int64_t uo_metal_destroy_render_target(uint64_t handle, uint64_t tid) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || tid == 0) return 0;
    if (m->active_rt_id == tid) {
        uo_end_encoder(m);
        m->active_target = nil;
        m->active_rt_id = 0;
        m->target_w = m->width;
        m->target_h = m->height;
    }
    return uo_list_remove(&m->targets, tid) ? 1 : 0;
}

int64_t uo_metal_draw_triangles(uint64_t handle, uint64_t source_kind, uint64_t source_id, const float *verts, size_t vert_len, uint64_t triangle_count) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    if (!m || !m->frame_active || !verts || triangle_count == 0) return 0;
    // One triangle = 3 vertices = 33 floats = 132 bytes; vertex 0 carries the
    // shader mode (matching SoftwareBackend, which shades each triangle with v0.shader).
    const size_t floats_per_tri = 33u;
    const size_t bytes_per_tri = floats_per_tri * sizeof(float);
    if (triangle_count > (uint64_t)(SIZE_MAX / bytes_per_tri)) return 0;
    size_t total_floats = (size_t)triangle_count * floats_per_tri;
    if (vert_len < total_floats) return 0;
    size_t total_bytes = (size_t)triangle_count * bytes_per_tri;

    uint32_t tex_w = 0, tex_h = 0;
    id<MTLTexture> src = uo_resolve_source(m, source_kind, source_id, &tex_w, &tex_h);
    if (!src) return 0;
    if (source_kind == 1u && m->active_rt_id == source_id) return 0;
    @autoreleasepool {
        if (!uo_pipeline_ensure(m)) return 0;
        uo_ensure_encoder(m);
        if (!m->enc) return 0;

        size_t buf_slot = 0;
        size_t base_offset = 0;
        if (!uo_vbuf_acquire(m, total_bytes, &buf_slot, &base_offset)) return 0;
        id<MTLBuffer> vbuf = m->vbuffers.slots[buf_slot].buffer;
        uint8_t *dst = (uint8_t *)[vbuf contents];
        if (!dst) return 0;
        memcpy(dst + base_offset, verts, total_bytes);

        int slot = uo_blend_mode_slot(m->blend);
        [m->enc setRenderPipelineState:m->pipelines[slot]];
        if (m->hue_lut) {
            [m->enc setFragmentTexture:m->hue_lut atIndex:1];
        } else {
            [m->enc setFragmentTexture:nil atIndex:1];
        }
        uo_apply_scissor(m);

        // Group consecutive triangles with the same shader mode into one draw call.
        uint64_t encoded_draws = 0u;
        size_t start_tri = 0;
        uint32_t group_shader = 0;
        for (size_t t = 0; t < (size_t)triangle_count; t++) {
            uint32_t shader = (uint32_t)verts[t * floats_per_tri + 9u];
            if (t == start_tri) {
                group_shader = shader;
                continue;
            }
            if (shader != group_shader) {
                size_t group_tris = t - start_tri;
                UoDrawParams dp;
                dp.target_w = (float)m->target_w;
                dp.target_h = (float)m->target_h;
                dp.tex_w = (float)tex_w;
                dp.tex_h = (float)tex_h;
                dp.brightlight = m->brightlight;
                dp.shader_mode = group_shader;
                dp.linear_filter = m->filter_linear;
                dp.clamp_enabled = m->clamp_enabled;
                dp.has_lut = m->hue_lut ? 1u : 0u;
                [m->enc setVertexBuffer:vbuf offset:(base_offset + start_tri * 3u * 11u * sizeof(float)) atIndex:0];
                [m->enc setVertexBytes:&dp length:sizeof(dp) atIndex:1];
                [m->enc setFragmentBytes:&dp length:sizeof(dp) atIndex:0];
                [m->enc setFragmentTexture:src atIndex:0];
                [m->enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:(NSUInteger)(group_tris * 3u)];
                encoded_draws += 1u;
                start_tri = t;
                group_shader = shader;
            }
        }
        if (start_tri < (size_t)triangle_count) {
            size_t group_tris = (size_t)triangle_count - start_tri;
            UoDrawParams dp;
            dp.target_w = (float)m->target_w;
            dp.target_h = (float)m->target_h;
            dp.tex_w = (float)tex_w;
            dp.tex_h = (float)tex_h;
            dp.brightlight = m->brightlight;
            dp.shader_mode = group_shader;
            dp.linear_filter = m->filter_linear;
            dp.clamp_enabled = m->clamp_enabled;
            dp.has_lut = m->hue_lut ? 1u : 0u;
            [m->enc setVertexBuffer:vbuf offset:(base_offset + start_tri * 3u * 11u * sizeof(float)) atIndex:0];
            [m->enc setVertexBytes:&dp length:sizeof(dp) atIndex:1];
            [m->enc setFragmentBytes:&dp length:sizeof(dp) atIndex:0];
            [m->enc setFragmentTexture:src atIndex:0];
            [m->enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:(NSUInteger)(group_tris * 3u)];
            encoded_draws += 1u;
        }
        m->draw_submissions += 1u;
        m->draw_calls += encoded_draws;
        m->triangles += triangle_count;
        m->encoded_bytes += (uint64_t)total_bytes;
        uo_sp_draw_event(m, triangle_count, encoded_draws, total_bytes);
    }
    return 1;
}

uint64_t uo_metal_buffer_allocations(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->buffer_allocations : 0u;
}

uint64_t uo_metal_buffer_reuses(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->buffer_reuses : 0u;
}

uint64_t uo_metal_buffer_bytes_allocated(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->buffer_bytes_allocated : 0u;
}

uint64_t uo_metal_pooled_buffers(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? (uint64_t)m->vbuffers.len : 0u;
}

uint64_t uo_metal_draw_submissions(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->draw_submissions : 0u;
}

uint64_t uo_metal_draw_calls(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->draw_calls : 0u;
}

uint64_t uo_metal_triangles(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->triangles : 0u;
}

uint64_t uo_metal_encoded_bytes(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->encoded_bytes : 0u;
}

uint64_t uo_metal_frame_encodes(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->frame_encodes : 0u;
}

uint64_t uo_metal_last_encode_ns(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->last_encode_ns : 0u;
}

uint64_t uo_metal_last_present_ns(uint64_t handle) {
    UoMetal *m = (UoMetal *)(uintptr_t)handle;
    return m ? m->last_present_ns : 0u;
}
