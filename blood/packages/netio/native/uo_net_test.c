// Deterministic loopback TLS WebSocket server used by netio tests. It binds only
// 127.0.0.1, uses the embedded self-signed test PKCS#12 fixture, performs a real
// TLS handshake, validates the HTTP Upgrade request and echoes one binary
// WebSocket message (unmasked server frame). Never reaches an external network.

#if defined(__APPLE__) || defined(__linux__)
#if defined(__APPLE__)
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#endif
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include "uo_net_test_fixture.h"
#include "uo_net_internal.h"

typedef struct UoTestTlsServer {
    int listen_fd;
    int client_fd;
    int port;
    int stop;
    pthread_t thread;
    int started;
} UoTestTlsServer;

static int test_send_all(int fd, const char *data, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(fd, data + sent, len - sent, 0);
        if (n <= 0) {
            if (n < 0 && errno == EINTR) continue;
            return -1;
        }
        sent += (size_t)n;
    }
    return 0;
}

static void test_base64(const uint8_t *in, size_t len, char *out) {
    static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t o = 0;
    for (size_t i = 0; i < len; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16;
        if (i + 1 < len) v |= (uint32_t)in[i + 1] << 8;
        if (i + 2 < len) v |= (uint32_t)in[i + 2];
        out[o++] = tbl[(v >> 18) & 63];
        out[o++] = tbl[(v >> 12) & 63];
        out[o++] = (i + 1 < len) ? tbl[(v >> 6) & 63] : '=';
        out[o++] = (i + 2 < len) ? tbl[v & 63] : '=';
    }
    out[o] = '\0';
}

static int test_find_header_end(const uint8_t *buf, size_t len) {
    if (len < 4) return -1;
    for (size_t i = 0; i + 3 < len; i++) {
        if (buf[i] == '\r' && buf[i + 1] == '\n' && buf[i + 2] == '\r' && buf[i + 3] == '\n') {
            return (int)(i + 4);
        }
    }
    return -1;
}

static int test_find_header(const char *req, size_t req_len, const char *name, char *out, size_t out_cap) {
    size_t name_len = strlen(name);
    const char *p = req;
    const char *end = req + req_len;
    while (p < end) {
        const char *line_end = strstr(p, "\r\n");
        if (line_end == NULL) line_end = end;
        if ((size_t)(line_end - p) > name_len && strncasecmp(p, name, name_len) == 0 && p[name_len] == ':') {
            const char *v = p + name_len + 1;
            while (v < line_end && (*v == ' ' || *v == '\t')) v++;
            size_t n = (size_t)(line_end - v);
            if (n >= out_cap) n = out_cap - 1;
            memcpy(out, v, n);
            out[n] = '\0';
            return 1;
        }
        if (line_end == end) break;
        p = line_end + 2;
    }
    return 0;
}

static int test_ws_read_frame(int fd, uint8_t *opcode, uint8_t *payload, size_t cap, size_t *out_len) {
    uint8_t head[2];
    if (recv(fd, head, 2, MSG_WAITALL) != 2) return -1;
    *opcode = head[0] & 0x0F;
    int masked = (head[1] & 0x80) != 0;
    uint64_t len = head[1] & 0x7F;
    if (len == 126) {
        uint8_t ext[2];
        if (recv(fd, ext, 2, MSG_WAITALL) != 2) return -1;
        len = ((uint64_t)ext[0] << 8) | ext[1];
    } else if (len == 127) {
        uint8_t ext[8];
        if (recv(fd, ext, 8, MSG_WAITALL) != 8) return -1;
        len = 0;
        for (int i = 0; i < 8; i++) len = (len << 8) | ext[i];
    }
    uint8_t mask[4] = { 0, 0, 0, 0 };
    if (masked && recv(fd, mask, 4, MSG_WAITALL) != 4) return -1;
    if (len > cap) return -1;
    size_t got = 0;
    while (got < (size_t)len) {
        ssize_t n = recv(fd, payload + got, (size_t)len - got, 0);
        if (n <= 0) return -1;
        got += (size_t)n;
    }
    if (masked) {
        for (size_t i = 0; i < got; i++) payload[i] ^= mask[i % 4];
    }
    *out_len = got;
    return 0;
}

static int test_ws_write_frame(int fd, uint8_t opcode, const uint8_t *payload, size_t len) {
    uint8_t head[4];
    size_t hl = 2;
    head[0] = (uint8_t)(0x80 | (opcode & 0x0F));
    if (len <= 125) {
        head[1] = (uint8_t)len;
    } else if (len <= 65535) {
        head[1] = 126;
        head[2] = (uint8_t)((len >> 8) & 0xFF);
        head[3] = (uint8_t)(len & 0xFF);
        hl = 4;
    } else {
        return -1;
    }
#if defined(__linux__)
    int sflags = MSG_NOSIGNAL;
#else
    int sflags = 0;
#endif
    if (send(fd, head, hl, sflags) != (ssize_t)hl) return -1;
    if (len > 0 && send(fd, payload, len, sflags) != (ssize_t)len) return -1;
    return 0;
}

static void *test_tls_server_main(void *arg) {
    UoTestTlsServer *s = (UoTestTlsServer *)arg;
    struct sockaddr_in peer;
    socklen_t plen = sizeof(peer);
    int cfd = accept(s->listen_fd, (struct sockaddr *)&peer, &plen);
    if (cfd < 0) return NULL;
    fcntl(cfd, F_SETFL, fcntl(cfd, F_GETFL, 0) | O_NONBLOCK);
#if defined(__APPLE__)
    { int one = 1; setsockopt(cfd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one)); }
#endif
    s->client_fd = cfd;
    uint64_t tls = uo_net_tls_server_new_p12(
        cfd,
        uo_net_test_server_p12,
        sizeof(uo_net_test_server_p12),
        (const uint8_t *)"bloodtest",
        9
    );
    if (tls == 0) {
        close(cfd);
        return NULL;
    }
    // Blocking server handshake on the blocking accepted socket.
    for (int i = 0; i < 4000; i++) {
        int64_t st = uo_net_tls_handshake(tls);
        if (st == 0) break;
        if (st < 0) {
            uo_net_tls_free(tls);
            close(cfd);
            return NULL;
        }
        usleep(5000);
    }
    char req[8192];
    size_t req_len = 0;
    int header_end = -1;
    while (req_len < sizeof(req) - 1) {
        int64_t n = uo_net_tls_read(tls, (uint8_t *)(req + req_len), sizeof(req) - 1 - req_len);
        if (n > 0) {
            req_len += (size_t)n;
            req[req_len] = '\0';
            header_end = test_find_header_end((const uint8_t *)req, req_len);
            if (header_end >= 0) break;
        } else if (n < 0) {
            break;
        } else {
            usleep(5000);
        }
    }
    if (header_end < 0) {
        uo_net_tls_shutdown(tls);
        uo_net_tls_free(tls);
        close(cfd);
        return NULL;
    }
    char key[256];
    if (!test_find_header(req, req_len, "Sec-WebSocket-Key", key, sizeof(key))) {
        uo_net_tls_shutdown(tls);
        uo_net_tls_free(tls);
        close(cfd);
        return NULL;
    }
    char material[512];
    snprintf(material, sizeof(material), "%s258EAFA5-E914-47DA-95CA-C5AB0DC85B11", key);
    uint8_t digest[20];
#if defined(__APPLE__)
    CC_SHA1(material, (CC_LONG)strlen(material), digest);
#else
    SHA1((const unsigned char *)material, strlen(material), digest);
#endif
    char accept[64];
    test_base64(digest, 20, accept);
    char resp[512];
    int rlen = snprintf(
        resp,
        sizeof(resp),
        "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n",
        accept
    );
    size_t written = 0;
    while (written < (size_t)rlen) {
        int64_t n = uo_net_tls_write(tls, (const uint8_t *)(resp + written), (size_t)rlen - written);
        if (n > 0) {
            written += (size_t)n;
        } else if (n < 0) {
            uo_net_tls_shutdown(tls);
            uo_net_tls_free(tls);
            close(cfd);
            return NULL;
        } else {
            usleep(2000);
        }
    }
    // Echo binary frames, answer ping with pong, stop on close/EOF.
    for (;;) {
        // Frame bytes are read directly through TLS, so use a small buffered
        // reader with blocking semantics by polling TLS reads.
        uint8_t head[2];
        size_t got = 0;
        while (got < 2) {
            int64_t n = uo_net_tls_read(tls, head + got, 2 - got);
            if (n > 0) got += (size_t)n;
            else if (n < 0) goto done;
            else usleep(2000);
        }
        uint8_t opcode = head[0] & 0x0F;
        int masked = (head[1] & 0x80) != 0;
        uint64_t len = head[1] & 0x7F;
        uint8_t ext[8];
        if (len == 126) {
            size_t eg = 0;
            while (eg < 2) {
                int64_t n = uo_net_tls_read(tls, ext + eg, 2 - eg);
                if (n > 0) eg += (size_t)n;
                else if (n < 0) goto done;
                else usleep(2000);
            }
            len = ((uint64_t)ext[0] << 8) | ext[1];
        } else if (len == 127) {
            size_t eg = 0;
            while (eg < 8) {
                int64_t n = uo_net_tls_read(tls, ext + eg, 8 - eg);
                if (n > 0) eg += (size_t)n;
                else if (n < 0) goto done;
                else usleep(2000);
            }
            len = 0;
            for (int i = 0; i < 8; i++) len = (len << 8) | ext[i];
        }
        uint8_t mask[4] = { 0, 0, 0, 0 };
        if (masked) {
            size_t mg = 0;
            while (mg < 4) {
                int64_t n = uo_net_tls_read(tls, mask + mg, 4 - mg);
                if (n > 0) mg += (size_t)n;
                else if (n < 0) goto done;
                else usleep(2000);
            }
        }
        if (len > 65535) goto done;
        uint8_t payload[65536];
        size_t pg = 0;
        while (pg < (size_t)len) {
            int64_t n = uo_net_tls_read(tls, payload + pg, (size_t)len - pg);
            if (n > 0) pg += (size_t)n;
            else if (n < 0) goto done;
            else usleep(2000);
        }
        if (masked) {
            for (size_t i = 0; i < pg; i++) payload[i] ^= mask[i % 4];
        }
        if (opcode == 8) {
            test_ws_write_frame(cfd, 8, payload, pg);
            break;
        } else if (opcode == 9) {
            // send pong through TLS
            uint8_t frame[140];
            size_t fl = 2;
            frame[0] = 0x8A;
            frame[1] = (uint8_t)pg;
            memcpy(frame + 2, payload, pg);
            fl += pg;
            size_t w = 0;
            while (w < fl) {
                int64_t n = uo_net_tls_write(tls, frame + w, fl - w);
                if (n > 0) w += (size_t)n;
                else if (n < 0) goto done;
                else usleep(2000);
            }
        } else if (opcode == 2) {
            uint8_t frame[140];
            size_t fl = 2;
            frame[0] = 0x82;
            if (pg <= 125) {
                frame[1] = (uint8_t)pg;
            } else {
                continue;
            }
            memcpy(frame + 2, payload, pg);
            fl += pg;
            size_t w = 0;
            while (w < fl) {
                int64_t n = uo_net_tls_write(tls, frame + w, fl - w);
                if (n > 0) w += (size_t)n;
                else if (n < 0) goto done;
                else usleep(2000);
            }
        }
    }
done:
    uo_net_tls_shutdown(tls);
    uo_net_tls_free(tls);
    close(cfd);
    return NULL;
}

uint64_t uo_net_test_tls_server_start(void) {
    UoTestTlsServer *s = (UoTestTlsServer *)calloc(1, sizeof(UoTestTlsServer));
    if (s == NULL) return 0;
    s->listen_fd = socket(AF_INET, SOCK_STREAM, 0);
    if (s->listen_fd < 0) {
        free(s);
        return 0;
    }
    int one = 1;
    setsockopt(s->listen_fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    if (bind(s->listen_fd, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(s->listen_fd, 4) != 0) {
        close(s->listen_fd);
        free(s);
        return 0;
    }
    socklen_t alen = sizeof(addr);
    if (getsockname(s->listen_fd, (struct sockaddr *)&addr, &alen) != 0) {
        close(s->listen_fd);
        free(s);
        return 0;
    }
    s->port = ntohs(addr.sin_port);
    if (pthread_create(&s->thread, NULL, test_tls_server_main, s) != 0) {
        close(s->listen_fd);
        free(s);
        return 0;
    }
    s->started = 1;
    return (uint64_t)(uintptr_t)s;
}

int64_t uo_net_test_tls_server_port(uint64_t handle) {
    if (handle == 0) return 0;
    UoTestTlsServer *s = (UoTestTlsServer *)(uintptr_t)handle;
    return (int64_t)s->port;
}

void uo_net_test_tls_server_stop(uint64_t handle) {
    if (handle == 0) return;
    UoTestTlsServer *s = (UoTestTlsServer *)(uintptr_t)handle;
    if (s->client_fd > 0) {
        shutdown(s->client_fd, SHUT_RDWR);
    }
    if (s->listen_fd >= 0) {
        shutdown(s->listen_fd, SHUT_RDWR);
        close(s->listen_fd);
        s->listen_fd = -1;
    }
    if (s->started) {
        pthread_join(s->thread, NULL);
    }
    free(s);
}

int64_t uo_net_test_ca_der(uint8_t *out, size_t cap) {
    size_t n = sizeof(uo_net_test_ca_fixture);
    if (out == NULL || cap < n) {
        return -(int64_t)n;
    }
    memcpy(out, uo_net_test_ca_fixture, n);
    return (int64_t)n;
}

#else

uint64_t uo_net_test_tls_server_start(void) { return 0; }
int64_t uo_net_test_ca_der(uint8_t *out, size_t cap) { (void)out; (void)cap; return -38; }
int64_t uo_net_test_tls_server_port(uint64_t handle) { (void)handle; return 0; }
void uo_net_test_tls_server_stop(uint64_t handle) { (void)handle; }

#endif
