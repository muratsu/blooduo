// Non-Apple stubs for the `uo_metal_*` C ABI. Keeps Linux/Windows builds
// compiling and linking; every function reports the Metal backend unavailable.

#include <stddef.h>
#include <stdint.h>

uint64_t uo_metal_clipboard_read(uint8_t *dst, size_t n) { (void)dst; (void)n; return 0; }
int64_t uo_metal_open_url(const uint8_t *text, size_t n) { (void)text; (void)n; return 0; }
void uo_metal_clipboard_write(const uint8_t *text, size_t n) { (void)text; (void)n; }
uint64_t uo_metal_pointer_event_pop(uint32_t *out) { (void)out; return 0; }
uint64_t uo_metal_cursor_select(uint16_t graphic, float scale) { (void)graphic; (void)scale; return 1; }
void uo_metal_cursor_load(uint16_t graphic, uint32_t w, uint32_t h, const uint32_t *pixels, size_t len) {
    (void)graphic; (void)w; (void)h; (void)pixels; (void)len;
}
int64_t uo_metal_window_state(uint64_t host, int64_t *out, size_t out_len) {
    (void)host; (void)out; (void)out_len; return 0;
}
int64_t uo_metal_window_apply_standard_chrome(uint64_t host) { (void)host; return 0; }
int64_t uo_metal_window_set_resizable(uint64_t host, uint64_t resizable) {
    (void)host; (void)resizable; return 0;
}
int64_t uo_metal_window_set_borderless(uint64_t host, uint64_t borderless) {
    (void)host; (void)borderless; return 0;
}
int64_t uo_metal_window_set_content_size(uint64_t host, uint32_t w_pt, uint32_t h_pt) {
    (void)host; (void)w_pt; (void)h_pt; return 0;
}
int64_t uo_metal_window_maximize(uint64_t host) { (void)host; return 0; }
int64_t uo_metal_window_restore(uint64_t host) { (void)host; return 0; }
int64_t uo_metal_window_set_fullscreen(uint64_t host, uint64_t fullscreen) {
    (void)host; (void)fullscreen; return 0;
}
uint64_t uo_metal_available(void) { return 0u; }
uint64_t uo_metal_create(uint32_t width, uint32_t height) { (void)width; (void)height; return 0u; }
void uo_metal_destroy(uint64_t handle) { (void)handle; }
int64_t uo_metal_last_error(uint64_t handle) { (void)handle; return -1; }
int64_t uo_metal_resize(uint64_t handle, uint32_t width, uint32_t height) { (void)handle; (void)width; (void)height; return 0; }
uint32_t uo_metal_width(uint64_t handle) { (void)handle; return 0u; }
uint32_t uo_metal_height(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_iosurface(uint64_t handle) { (void)handle; return 0u; }
int64_t uo_metal_set_hue_lut(uint64_t handle, const uint8_t *rgba, size_t len) { (void)handle; (void)rgba; (void)len; return 0; }
void uo_metal_set_brightlight(uint64_t handle, float value) { (void)handle; (void)value; }
int64_t uo_metal_begin_frame(uint64_t handle, uint32_t width, uint32_t height, uint32_t rgba_packed) { (void)handle; (void)width; (void)height; (void)rgba_packed; return 0; }
int64_t uo_metal_end_frame(uint64_t handle) { (void)handle; return 0; }
int64_t uo_metal_present(uint64_t handle) { (void)handle; return 0; }
uint32_t uo_metal_presented_width(uint64_t handle) { (void)handle; return 0u; }
uint32_t uo_metal_presented_height(uint64_t handle) { (void)handle; return 0u; }
int64_t uo_metal_presented_copy(uint64_t handle, uint8_t *out, size_t len) { (void)handle; (void)out; (void)len; return 0; }
int64_t uo_metal_read_pixels(uint64_t handle, uint8_t *out, size_t len) { (void)handle; (void)out; (void)len; return 0; }
int64_t uo_metal_set_render_target(uint64_t handle, uint64_t rt_id) { (void)handle; (void)rt_id; return 0; }
int64_t uo_metal_set_viewport(uint64_t handle, int32_t x, int32_t y, int32_t w, int32_t h) { (void)handle; (void)x; (void)y; (void)w; (void)h; return 0; }
int64_t uo_metal_clear(uint64_t handle, uint32_t rgba_packed) { (void)handle; (void)rgba_packed; return 0; }
int64_t uo_metal_set_scissor(uint64_t handle, uint64_t enabled, int32_t x, int32_t y, int32_t w, int32_t h) { (void)handle; (void)enabled; (void)x; (void)y; (void)w; (void)h; return 0; }
void uo_metal_set_blend(uint64_t handle, uint32_t mode) { (void)handle; (void)mode; }
void uo_metal_set_sampler(uint64_t handle, uint32_t filter_linear, uint32_t clamp_enabled) { (void)handle; (void)filter_linear; (void)clamp_enabled; }
int64_t uo_metal_create_texture(uint64_t handle, uint64_t id, uint32_t width, uint32_t height, const uint8_t *pixels, size_t len) { (void)handle; (void)id; (void)width; (void)height; (void)pixels; (void)len; return 0; }
int64_t uo_metal_update_texture(uint64_t handle, uint64_t id, uint32_t x, uint32_t y, uint32_t width, uint32_t height, const uint8_t *pixels, size_t len) { (void)handle; (void)id; (void)x; (void)y; (void)width; (void)height; (void)pixels; (void)len; return 0; }
int64_t uo_metal_destroy_texture(uint64_t handle, uint64_t id) { (void)handle; (void)id; return 0; }
int64_t uo_metal_create_render_target(uint64_t handle, uint64_t id, uint32_t width, uint32_t height) { (void)handle; (void)id; (void)width; (void)height; return 0; }
int64_t uo_metal_destroy_render_target(uint64_t handle, uint64_t id) { (void)handle; (void)id; return 0; }
int64_t uo_metal_draw_triangles(uint64_t handle, uint64_t source_kind, uint64_t source_id, const float *verts, size_t vert_len, uint64_t triangle_count) {
    (void)handle; (void)source_kind; (void)source_id; (void)verts; (void)vert_len; (void)triangle_count; return 0;
}
uint64_t uo_metal_buffer_allocations(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_buffer_reuses(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_buffer_bytes_allocated(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_pooled_buffers(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_draw_submissions(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_draw_calls(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_triangles(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_encoded_bytes(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_frame_encodes(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_last_encode_ns(uint64_t handle) { (void)handle; return 0u; }
uint64_t uo_metal_last_present_ns(uint64_t handle) { (void)handle; return 0u; }
