// Native transport shims for classicuo.netio.
//
// ICMP echo (server selection probes): unprivileged SOCK_DGRAM IPPROTO_ICMP on
// macOS and Linux; other platforms return guarded "unavailable" stubs so the
// Blood probe falls back to TCP connect.

#if defined(__APPLE__) || defined(__linux__)
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#else
#include <stddef.h>
#include <stdint.h>
#endif

static uint16_t uo_net_icmp_checksum(const uint8_t *data, size_t len) {
    uint32_t sum = 0;
    size_t i = 0;
    while (i + 1 < len) {
        sum += ((uint32_t)data[i] << 8) | (uint32_t)data[i + 1];
        i += 2;
    }
    if (i < len) {
        sum += (uint32_t)data[i] << 8;
    }
    while ((sum >> 16) != 0) {
        sum = (sum & 0xFFFFu) + (sum >> 16);
    }
    return (uint16_t)(~sum);
}

int64_t uo_net_icmp_available(void) {
#if defined(__APPLE__) || defined(__linux__)
    return 1;
#else
    return 0;
#endif
}

int64_t uo_net_icmp_open(void) {
#if defined(__APPLE__) || defined(__linux__)
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_ICMP);
    if (fd < 0) {
        return -(int64_t)errno;
    }
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0) {
        int err = errno;
        close(fd);
        return -(int64_t)err;
    }
    if (fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
        int err = errno;
        close(fd);
        return -(int64_t)err;
    }
    return (int64_t)fd;
#else
    return -38; // ENOSYS
#endif
}

int64_t uo_net_icmp_close(int32_t fd) {
#if defined(__APPLE__) || defined(__linux__)
    if (fd >= 0) {
        close((int)fd);
    }
#else
    (void)fd;
#endif
    return 0;
}

int64_t uo_net_icmp_send(
    int32_t fd,
    uint32_t address,
    uint16_t ident,
    uint16_t seq,
    uint64_t cookie
) {
#if defined(__APPLE__) || defined(__linux__)
    if (fd < 0 || address == 0) {
        return -22; // EINVAL
    }
    uint8_t packet[16];
    memset(packet, 0, sizeof(packet));
    packet[0] = 8; // ICMP echo request
    packet[1] = 0;
    packet[4] = (uint8_t)((ident >> 8) & 0xFF);
    packet[5] = (uint8_t)(ident & 0xFF);
    packet[6] = (uint8_t)((seq >> 8) & 0xFF);
    packet[7] = (uint8_t)(seq & 0xFF);
    for (int i = 0; i < 8; i++) {
        packet[8 + i] = (uint8_t)((cookie >> (56 - i * 8)) & 0xFF);
    }
    uint16_t sum = uo_net_icmp_checksum(packet, sizeof(packet));
    packet[2] = (uint8_t)((sum >> 8) & 0xFF);
    packet[3] = (uint8_t)(sum & 0xFF);

    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_addr.s_addr = htonl(address);
    ssize_t n;
    do {
        n = sendto((int)fd, packet, sizeof(packet), 0, (struct sockaddr *)&dst, sizeof(dst));
    } while (n < 0 && errno == EINTR);
    if (n < 0) {
        return -(int64_t)errno;
    }
    if (n != (ssize_t)sizeof(packet)) {
        return -5; // EIO
    }
    return 0;
#else
    (void)fd;
    (void)address;
    (void)ident;
    (void)seq;
    (void)cookie;
    return -38; // ENOSYS
#endif
}

// Returns 1 when a matching echo reply was consumed, 0 when no matching reply is
// ready (EAGAIN), or a negative errno on a hard socket error.
int64_t uo_net_icmp_try_recv(
    int32_t fd,
    uint16_t ident,
    uint16_t seq,
    uint64_t cookie
) {
#if defined(__APPLE__) || defined(__linux__)
    if (fd < 0) {
        return -9; // EBADF
    }
    for (;;) {
        uint8_t buf[512];
        ssize_t n = recvfrom((int)fd, buf, sizeof(buf), 0, NULL, NULL);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            if (errno == EAGAIN || errno == EWOULDBLOCK) {
                return 0;
            }
            return -(int64_t)errno;
        }
        if (n < 8) {
            continue;
        }
        const uint8_t *p = buf;
        size_t len = (size_t)n;
        // macOS DGRAM ICMP sockets deliver the IPv4 header; Linux ping sockets
        // deliver the ICMP message alone.
        if (len >= 20 && (p[0] >> 4) == 4) {
            size_t ihl = (size_t)(p[0] & 0x0F) * 4u;
            if (ihl < 20 || len < ihl) {
                continue;
            }
            p += ihl;
            len -= ihl;
        }
        if (len < 16) {
            continue;
        }
        if (p[0] != 0 || p[1] != 0) {
            continue; // not an echo reply
        }
        uint16_t rseq = (uint16_t)(((uint16_t)p[6] << 8) | p[7]);
        uint64_t rcookie = 0;
        for (int i = 0; i < 8; i++) {
            rcookie = (rcookie << 8) | (uint64_t)p[8 + i];
        }
        if (rseq != seq || rcookie != cookie) {
            continue;
        }
        // Linux ping sockets may rewrite the identifier to the socket port, so
        // accept either the requested identifier or the echoed cookie match.
        (void)ident;
        return 1;
    }
#else
    (void)fd;
    (void)ident;
    (void)seq;
    (void)cookie;
    return -38; // ENOSYS
#endif
}
