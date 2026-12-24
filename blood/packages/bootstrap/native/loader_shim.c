// Platform native library loader for classicuo.bootstrap.
//
// Mirrors ClassicUO.Bootstrap/src/LibraryLoader.cs:
// - Windows: LoadLibraryExW(name, NULL, LOAD_WITH_ALTERED_SEARCH_PATH),
//   GetProcAddress (ANSI), FreeLibrary.
// - Unix (macOS/Linux): dlopen(name, RTLD_NOW), dlsym, dlclose.
// - Unsupported targets compile the same symbols as guarded stubs returning 0.
//
// Names are passed as UTF-8 (ptr, len) rather than C strings so Blood callers do not
// need an arena marshaller; the shim adds the NUL terminator.

#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static int g_loader_last_error = 0;

static wchar_t *cuo_utf8_to_wide(const uint8_t *name, size_t len) {
    if (name == NULL) {
        return NULL;
    }
    int chars = MultiByteToWideChar(CP_UTF8, 0, (const char *)name, (int)len, NULL, 0);
    if (chars <= 0) {
        return NULL;
    }
    wchar_t *wide = (wchar_t *)calloc((size_t)chars + 1u, sizeof(wchar_t));
    if (wide == NULL) {
        return NULL;
    }
    if (MultiByteToWideChar(CP_UTF8, 0, (const char *)name, (int)len, wide, chars) <= 0) {
        free(wide);
        return NULL;
    }
    return wide;
}

uint64_t cuo_native_loader_load(const uint8_t *name, size_t len) {
    wchar_t *wide = cuo_utf8_to_wide(name, len);
    if (wide == NULL) {
        g_loader_last_error = 87; // ERROR_INVALID_PARAMETER
        return 0u;
    }
    // LOAD_WITH_ALTERED_SEARCH_PATH = 0x00000008 (LibraryLoader.cs).
    HMODULE module = LoadLibraryExW(wide, NULL, 0x00000008u);
    g_loader_last_error = module == NULL ? (int)GetLastError() : 0;
    free(wide);
    return (uint64_t)(uintptr_t)module;
}

uint64_t cuo_native_loader_symbol(uint64_t handle, const uint8_t *name, size_t len) {
    if (handle == 0u || name == NULL) {
        g_loader_last_error = 87;
        return 0u;
    }
    char *terminated = (char *)malloc(len + 1u);
    if (terminated == NULL) {
        g_loader_last_error = 8; // ERROR_NOT_ENOUGH_MEMORY
        return 0u;
    }
    memcpy(terminated, name, len);
    terminated[len] = '\0';
    FARPROC proc = GetProcAddress((HMODULE)(uintptr_t)handle, terminated);
    g_loader_last_error = proc == NULL ? (int)GetLastError() : 0;
    free(terminated);
    return (uint64_t)(uintptr_t)proc;
}

int32_t cuo_native_loader_free(uint64_t handle) {
    if (handle == 0u) {
        return 0;
    }
    BOOL ok = FreeLibrary((HMODULE)(uintptr_t)handle);
    g_loader_last_error = ok ? 0 : (int)GetLastError();
    return ok ? 0 : -1;
}

int32_t cuo_native_loader_last_error(void) {
    return (int32_t)g_loader_last_error;
}

int32_t cuo_native_loader_available(void) {
    return 1;
}

#elif defined(__APPLE__) || defined(__linux__)
#include <dlfcn.h>

// LibraryLoader.cs UnixNativeLoader.RTLD_NOW.
#ifndef RTLD_NOW
#define RTLD_NOW 0x002
#endif

static char g_loader_error[256];

static void cuo_loader_set_error(void) {
    const char *err = dlerror();
    if (err == NULL) {
        g_loader_error[0] = '\0';
    } else {
        strncpy(g_loader_error, err, sizeof(g_loader_error) - 1u);
        g_loader_error[sizeof(g_loader_error) - 1u] = '\0';
    }
}

static char *cuo_dup_name(const uint8_t *name, size_t len) {
    if (name == NULL) {
        return NULL;
    }
    char *terminated = (char *)malloc(len + 1u);
    if (terminated == NULL) {
        return NULL;
    }
    memcpy(terminated, name, len);
    terminated[len] = '\0';
    return terminated;
}

uint64_t cuo_native_loader_load(const uint8_t *name, size_t len) {
    char *terminated = cuo_dup_name(name, len);
    if (terminated == NULL) {
        g_loader_error[0] = '\0';
        return 0u;
    }
    dlerror();
    void *handle = dlopen(terminated, RTLD_NOW);
    if (handle == NULL) {
        cuo_loader_set_error();
    } else {
        g_loader_error[0] = '\0';
    }
    free(terminated);
    return (uint64_t)(uintptr_t)handle;
}

uint64_t cuo_native_loader_symbol(uint64_t handle, const uint8_t *name, size_t len) {
    if (handle == 0u) {
        g_loader_error[0] = '\0';
        return 0u;
    }
    char *terminated = cuo_dup_name(name, len);
    if (terminated == NULL) {
        return 0u;
    }
    dlerror();
    void *symbol = dlsym((void *)(uintptr_t)handle, terminated);
    if (symbol == NULL) {
        cuo_loader_set_error();
    } else {
        g_loader_error[0] = '\0';
    }
    free(terminated);
    return (uint64_t)(uintptr_t)symbol;
}

int32_t cuo_native_loader_free(uint64_t handle) {
    if (handle == 0u) {
        return 0;
    }
    dlerror();
    int rc = dlclose((void *)(uintptr_t)handle);
    if (rc != 0) {
        cuo_loader_set_error();
    } else {
        g_loader_error[0] = '\0';
    }
    return (int32_t)rc;
}

// Returns the last loader error description length (0 when none); callers can read it
// through cuo_native_loader_last_error_copy.
int32_t cuo_native_loader_last_error(void) {
    return (int32_t)strlen(g_loader_error);
}

uint64_t cuo_native_loader_last_error_copy(uint8_t *out, size_t cap) {
    size_t len = strlen(g_loader_error);
    size_t n = len < cap ? len : cap;
    if (out != NULL && n > 0u) {
        memcpy(out, g_loader_error, n);
    }
    return (uint64_t)n;
}

int32_t cuo_native_loader_available(void) {
    return 1;
}

#else
// Guarded stub for unsupported targets.
uint64_t cuo_native_loader_load(const uint8_t *name, size_t len) {
    (void)name;
    (void)len;
    return 0u;
}

uint64_t cuo_native_loader_symbol(uint64_t handle, const uint8_t *name, size_t len) {
    (void)handle;
    (void)name;
    (void)len;
    return 0u;
}

int32_t cuo_native_loader_free(uint64_t handle) {
    (void)handle;
    return 0;
}

int32_t cuo_native_loader_last_error(void) {
    return 0;
}

uint64_t cuo_native_loader_last_error_copy(uint8_t *out, size_t cap) {
    (void)out;
    (void)cap;
    return 0u;
}

int32_t cuo_native_loader_available(void) {
    return 0;
}
#endif
