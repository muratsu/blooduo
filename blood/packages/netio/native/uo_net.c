// Native transport shims for classicuo.netio.
//
// ICMP echo (server selection probes): unprivileged SOCK_DGRAM IPPROTO_ICMP on
// macOS and Linux; other platforms return guarded "unavailable" stubs so the
// Blood probe falls back to TCP connect.
//
// TLS client: macOS Security.framework SecureTransport (with explicit SecTrust
// certificate-chain + hostname verification, optional custom CA anchors, SNI and
// ALPN http/1.1); Linux OpenSSL (TLS_client_method, default verify paths or a
// custom CA DER, SNI, hostname/IP verification, ALPN). Windows/other targets link
// guarded stubs returning unavailable so wss fails cleanly.

#if defined(__APPLE__)
#include <Security/Security.h>
#include <Security/SecureTransport.h>
#include <CoreFoundation/CoreFoundation.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include <stdio.h>
#define UO_NET_POSIX 1
#define UO_NET_APPLE 1
#elif defined(__linux__)
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <openssl/err.h>
#include <openssl/pkcs12.h>
#include <openssl/ssl.h>
#include <openssl/x509.h>
#include <openssl/x509v3.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#define UO_NET_POSIX 1
#define UO_NET_OPENSSL 1
#else
#include <stddef.h>
#include <stdint.h>
#endif

// ---------------------------------------------------------------------------
// ICMP echo helper
// ---------------------------------------------------------------------------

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
#ifdef UO_NET_POSIX
    return 1;
#else
    return 0;
#endif
}

int64_t uo_net_icmp_open(void) {
#ifdef UO_NET_POSIX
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
#ifdef UO_NET_POSIX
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
#ifdef UO_NET_POSIX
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
#ifdef UO_NET_POSIX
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

// ---------------------------------------------------------------------------
// TLS client / server context
// ---------------------------------------------------------------------------

typedef struct UoTls {
    int fd;
    int is_server;
    int verify;
    int want; // 1 read, 2 write
    int handshake_done;
    int closed;
    int64_t last_error;
#if defined(UO_NET_APPLE)
    SSLContextRef ctx;
    CFArrayRef anchors;
    CFArrayRef certs;
    CFArrayRef identity_items;
#elif defined(UO_NET_OPENSSL)
    SSL_CTX *ctx;
    SSL *ssl;
#endif
    char *host;
} UoTls;

static int64_t g_uo_net_tls_global_error = 0;

int64_t uo_net_tls_available(void) {
#if defined(UO_NET_POSIX)
    return 1;
#else
    return 0;
#endif
}

int64_t uo_net_tls_last_global_error(void) {
    return g_uo_net_tls_global_error;
}

int64_t uo_net_tls_last_error(uint64_t handle) {
    if (handle == 0) {
        return g_uo_net_tls_global_error;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
    return h->last_error;
}

int64_t uo_net_tls_io_dir(uint64_t handle) {
    if (handle == 0) {
        return 0;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
    return (int64_t)h->want;
}

static int uo_net_host_is_ip(const char *host) {
    struct in_addr a4;
    struct in6_addr a6;
    if (host == NULL) {
        return 0;
    }
    return inet_pton(AF_INET, host, &a4) == 1 || inet_pton(AF_INET6, host, &a6) == 1;
}

#if defined(UO_NET_APPLE)

static OSStatus uo_net_st_read(SSLConnectionRef conn, void *data, size_t *len) {
    UoTls *h = (UoTls *)conn;
    h->want = 1;
    ssize_t n = recv(h->fd, data, *len, 0);
    if (n < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) {
            *len = 0;
            return errSSLWouldBlock;
        }
        *len = 0;
        h->last_error = errno;
        return errSecIO;
    }
    *len = (size_t)n;
    return n == 0 ? errSSLClosedGraceful : noErr;
}

static OSStatus uo_net_st_write(SSLConnectionRef conn, const void *data, size_t *len) {
    UoTls *h = (UoTls *)conn;
    h->want = 2;
    ssize_t n = send(h->fd, data, *len, 0);
    if (n < 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR) {
            *len = 0;
            return errSSLWouldBlock;
        }
        *len = 0;
        h->last_error = errno;
        return errSecIO;
    }
    *len = (size_t)n;
    return noErr;
}

static int uo_net_apple_eval_trust(UoTls *h) {
    SecTrustRef trust = NULL;
    OSStatus st = SSLCopyPeerTrust(h->ctx, &trust);
    if (st != noErr || trust == NULL) {
        h->last_error = st != noErr ? (int64_t)st : -9807;
        return -1;
    }
    CFStringRef cfhost = CFStringCreateWithCString(
        kCFAllocatorDefault,
        h->host != NULL ? h->host : "localhost",
        kCFStringEncodingUTF8
    );
    SecPolicyRef policy = SecPolicyCreateSSL(true, cfhost);
    SecTrustSetPolicies(trust, policy);
    if (h->anchors != NULL) {
        SecTrustSetAnchorCertificates(trust, h->anchors);
        SecTrustSetAnchorCertificatesOnly(trust, true);
    }
    CFErrorRef err = NULL;
    bool ok = SecTrustEvaluateWithError(trust, &err);
    if (!ok) {
        h->last_error = err != NULL ? (int64_t)CFErrorGetCode(err) : -9807;
    }
    if (err != NULL) {
        CFRelease(err);
    }
    if (policy != NULL) {
        CFRelease(policy);
    }
    if (cfhost != NULL) {
        CFRelease(cfhost);
    }
    CFRelease(trust);
    return ok ? 0 : -1;
}

static CFDataRef uo_net_cf_data(const uint8_t *bytes, size_t len) {
    if (bytes == NULL || len == 0) {
        return NULL;
    }
    return CFDataCreate(kCFAllocatorDefault, bytes, (CFIndex)len);
}

static UoTls *uo_net_tls_base_new(int fd, const uint8_t *host, size_t host_len, int is_server) {
    UoTls *h = (UoTls *)calloc(1, sizeof(UoTls));
    if (h == NULL) {
        g_uo_net_tls_global_error = -108;
        return NULL;
    }
    h->fd = fd;
    h->is_server = is_server;
    h->want = 1;
    if (host != NULL && host_len > 0) {
        h->host = (char *)malloc(host_len + 1);
        if (h->host == NULL) {
            free(h);
            g_uo_net_tls_global_error = -108;
            return NULL;
        }
        memcpy(h->host, host, host_len);
        h->host[host_len] = '\0';
    }
    {
        int one = 1;
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one));
    }
    if (!is_server) {
        h->ctx = SSLCreateContext(kCFAllocatorDefault, kSSLClientSide, kSSLStreamType);
        if (h->ctx == NULL) {
            free(h->host);
            free(h);
            g_uo_net_tls_global_error = -108;
            return NULL;
        }
        SSLSetIOFuncs(h->ctx, uo_net_st_read, uo_net_st_write);
        SSLSetConnection(h->ctx, (SSLConnectionRef)h);
        SSLSetProtocolVersionMin(h->ctx, kTLSProtocol12);
        CFStringRef alpn = CFStringCreateWithCString(kCFAllocatorDefault, "http/1.1", kCFStringEncodingUTF8);
        if (alpn != NULL) {
            const void *items[1] = { alpn };
            CFArrayRef protocols = CFArrayCreate(kCFAllocatorDefault, items, 1, &kCFTypeArrayCallBacks);
            if (protocols != NULL) {
                SSLSetALPNProtocols(h->ctx, protocols);
                CFRelease(protocols);
            }
            CFRelease(alpn);
        }
        if (h->host != NULL) {
            SSLSetPeerDomainName(h->ctx, h->host, strlen(h->host));
        }
        SSLSetSessionOption(h->ctx, kSSLSessionOptionBreakOnServerAuth, true);
    }
    return h;
}

#elif defined(UO_NET_OPENSSL)

static UoTls *uo_net_tls_base_new(int fd, const uint8_t *host, size_t host_len, int is_server) {
    UoTls *h = (UoTls *)calloc(1, sizeof(UoTls));
    if (h == NULL) {
        g_uo_net_tls_global_error = -108;
        return NULL;
    }
    h->fd = fd;
    h->is_server = is_server;
    h->want = 1;
    if (host != NULL && host_len > 0) {
        h->host = (char *)malloc(host_len + 1);
        if (h->host == NULL) {
            free(h);
            g_uo_net_tls_global_error = -108;
            return NULL;
        }
        memcpy(h->host, host, host_len);
        h->host[host_len] = '\0';
    }
    h->ctx = SSL_CTX_new(is_server ? TLS_server_method() : TLS_client_method());
    if (h->ctx == NULL) {
        free(h->host);
        free(h);
        g_uo_net_tls_global_error = -1000;
        return NULL;
    }
    SSL_CTX_set_min_proto_version(h->ctx, TLS1_2_VERSION);
    h->ssl = SSL_new(h->ctx);
    if (h->ssl == NULL) {
        SSL_CTX_free(h->ctx);
        free(h->host);
        free(h);
        g_uo_net_tls_global_error = -1000;
        return NULL;
    }
    SSL_set_fd(h->ssl, fd);
    if (is_server) {
        SSL_set_accept_state(h->ssl);
    } else {
        SSL_set_connect_state(h->ssl);
        static const unsigned char alpn[] = { 8, 'h', 't', 't', 'p', '/', '1', '.', '1' };
        SSL_set_alpn_protos(h->ssl, alpn, sizeof(alpn));
        if (h->host != NULL && !uo_net_host_is_ip(h->host)) {
            SSL_set_tlsext_host_name(h->ssl, h->host);
        }
    }
    return h;
}

#endif

#ifdef UO_NET_POSIX

static void uo_net_tls_destroy(UoTls *h) {
    if (h == NULL) {
        return;
    }
#if defined(UO_NET_APPLE)
    if (h->ctx != NULL) {
        SSLDisposeContext(h->ctx);
    }
    if (h->anchors != NULL) {
        CFRelease(h->anchors);
    }
    if (h->certs != NULL) {
        CFRelease(h->certs);
    }
    if (h->identity_items != NULL) {
        CFRelease(h->identity_items);
    }
#elif defined(UO_NET_OPENSSL)
    if (h->ssl != NULL) {
        SSL_free(h->ssl);
    }
    if (h->ctx != NULL) {
        SSL_CTX_free(h->ctx);
    }
#endif
    free(h->host);
    free(h);
}

uint64_t uo_net_tls_client_new(
    int32_t fd,
    const uint8_t *host,
    size_t host_len,
    uint64_t verify,
    const uint8_t *ca_der,
    size_t ca_len
) {
    if (fd < 0) {
        g_uo_net_tls_global_error = -22;
        return 0;
    }
    UoTls *h = uo_net_tls_base_new((int)fd, host, host_len, 0);
    if (h == NULL) {
        return 0;
    }
    h->verify = verify != 0 ? 1 : 0;
#if defined(UO_NET_APPLE)
    if (ca_len > 0 && ca_der != NULL) {
        CFDataRef data = uo_net_cf_data(ca_der, ca_len);
        SecCertificateRef cert = data != NULL
            ? SecCertificateCreateWithData(kCFAllocatorDefault, data)
            : NULL;
        if (data != NULL) {
            CFRelease(data);
        }
        if (cert == NULL) {
            h->last_error = -9807;
            g_uo_net_tls_global_error = -9807;
            uo_net_tls_destroy(h);
            return 0;
        }
        const void *items[1] = { cert };
        h->anchors = CFArrayCreate(kCFAllocatorDefault, items, 1, &kCFTypeArrayCallBacks);
        CFRelease(cert);
        if (h->anchors == NULL) {
            g_uo_net_tls_global_error = -108;
            uo_net_tls_destroy(h);
            return 0;
        }
    }
#elif defined(UO_NET_OPENSSL)
    if (h->verify) {
        if (ca_len > 0 && ca_der != NULL) {
            const unsigned char *p = ca_der;
            X509 *cert = d2i_X509(NULL, &p, (long)ca_len);
            X509_STORE *store = X509_STORE_new();
            if (cert == NULL || store == NULL || X509_STORE_add_cert(store, cert) != 1) {
                if (cert != NULL) {
                    X509_free(cert);
                }
                if (store != NULL) {
                    X509_STORE_free(store);
                }
                h->last_error = -9807;
                g_uo_net_tls_global_error = -9807;
                uo_net_tls_destroy(h);
                return 0;
            }
            X509_free(cert);
            SSL_CTX_set_cert_store(h->ctx, store);
        } else {
            SSL_CTX_set_default_verify_paths(h->ctx);
        }
        SSL_CTX_set_verify(h->ctx, SSL_VERIFY_PEER, NULL);
        if (h->host != NULL) {
            if (uo_net_host_is_ip(h->host)) {
                X509_VERIFY_PARAM *param = SSL_get0_param(h->ssl);
                X509_VERIFY_PARAM_set1_ip_asc(param, h->host);
            } else {
                SSL_set1_host(h->ssl, h->host);
            }
        }
    } else {
        SSL_CTX_set_verify(h->ctx, SSL_VERIFY_NONE, NULL);
    }
#endif
    return (uint64_t)(uintptr_t)h;
}

// Creates a TLS server context from a PKCS#12 identity bundle (used by the
// deterministic loopback test server and available to native callers).
uint64_t uo_net_tls_server_new_p12(
    int32_t fd,
    const uint8_t *p12_der,
    size_t p12_len,
    const uint8_t *password,
    size_t password_len
) {
    if (fd < 0 || p12_der == NULL || p12_len == 0) {
        g_uo_net_tls_global_error = -22;
        return 0;
    }
    char *pass = (char *)malloc(password_len + 1);
    if (pass == NULL) {
        g_uo_net_tls_global_error = -108;
        return 0;
    }
    if (password != NULL && password_len > 0) {
        memcpy(pass, password, password_len);
    }
    pass[password_len] = '\0';
    UoTls *h = uo_net_tls_base_new((int)fd, NULL, 0, 1);
    if (h == NULL) {
        free(pass);
        return 0;
    }
#if defined(UO_NET_APPLE)
    CFDataRef data = uo_net_cf_data(p12_der, p12_len);
    CFStringRef cfpass = CFStringCreateWithCString(kCFAllocatorDefault, pass, kCFStringEncodingUTF8);
    const void *keys[2] = { kSecImportExportPassphrase, kSecImportToMemoryOnly };
    const void *vals[2] = { cfpass, kCFBooleanTrue };
    CFDictionaryRef opts = CFDictionaryCreate(
        kCFAllocatorDefault,
        keys,
        vals,
        2,
        &kCFTypeDictionaryKeyCallBacks,
        &kCFTypeDictionaryValueCallBacks
    );
    CFArrayRef items = NULL;
    OSStatus st = (data != NULL && opts != NULL)
        ? SecPKCS12Import(data, opts, &items)
        : -50;
    if (data != NULL) {
        CFRelease(data);
    }
    if (opts != NULL) {
        CFRelease(opts);
    }
    if (cfpass != NULL) {
        CFRelease(cfpass);
    }
    if (st != noErr || items == NULL || CFArrayGetCount(items) == 0) {
        h->last_error = st != noErr ? (int64_t)st : -50;
        g_uo_net_tls_global_error = h->last_error;
        if (items != NULL) {
            CFRelease(items);
        }
        free(pass);
        uo_net_tls_destroy(h);
        return 0;
    }
    CFDictionaryRef item = (CFDictionaryRef)CFArrayGetValueAtIndex(items, 0);
    SecIdentityRef identity = (SecIdentityRef)CFDictionaryGetValue(item, kSecImportItemIdentity);
    if (identity == NULL) {
        g_uo_net_tls_global_error = -50;
        CFRelease(items);
        free(pass);
        uo_net_tls_destroy(h);
        return 0;
    }
    const void *cert_items[1] = { identity };
    h->certs = CFArrayCreate(kCFAllocatorDefault, cert_items, 1, &kCFTypeArrayCallBacks);
    h->identity_items = items;
    h->ctx = SSLCreateContext(kCFAllocatorDefault, kSSLServerSide, kSSLStreamType);
    if (h->ctx != NULL) {
        SSLSetIOFuncs(h->ctx, uo_net_st_read, uo_net_st_write);
        SSLSetConnection(h->ctx, (SSLConnectionRef)h);
        SSLSetProtocolVersionMin(h->ctx, kTLSProtocol12);
    }
    st = (h->certs != NULL && h->ctx != NULL) ? SSLSetCertificate(h->ctx, h->certs) : -108;
    if (st != noErr) {
        h->last_error = (int64_t)st;
        g_uo_net_tls_global_error = (int64_t)st;
        free(pass);
        uo_net_tls_destroy(h);
        return 0;
    }
#elif defined(UO_NET_OPENSSL)
    const unsigned char *p = p12_der;
    PKCS12 *p12 = d2i_PKCS12(NULL, &p, (long)p12_len);
    EVP_PKEY *pkey = NULL;
    X509 *cert = NULL;
    STACK_OF(X509) *ca = NULL;
    if (p12 == NULL || PKCS12_parse(p12, pass, &pkey, &cert, &ca) != 1 || cert == NULL || pkey == NULL) {
        h->last_error = -50;
        g_uo_net_tls_global_error = -50;
        if (p12 != NULL) {
            PKCS12_free(p12);
        }
        if (pkey != NULL) {
            EVP_PKEY_free(pkey);
        }
        if (cert != NULL) {
            X509_free(cert);
        }
        if (ca != NULL) {
            sk_X509_pop_free(ca, X509_free);
        }
        free(pass);
        uo_net_tls_destroy(h);
        return 0;
    }
    if (SSL_use_certificate(h->ssl, cert) != 1 || SSL_use_PrivateKey(h->ssl, pkey) != 1) {
        g_uo_net_tls_global_error = -50;
        PKCS12_free(p12);
        EVP_PKEY_free(pkey);
        X509_free(cert);
        sk_X509_pop_free(ca, X509_free);
        free(pass);
        uo_net_tls_destroy(h);
        return 0;
    }
    if (ca != NULL) {
        while (sk_X509_num(ca) > 0) {
            X509 *extra = sk_X509_shift(ca);
            SSL_CTX_add_extra_chain_cert(h->ctx, extra);
        }
        sk_X509_free(ca);
    }
    PKCS12_free(p12);
    EVP_PKEY_free(pkey);
    X509_free(cert);
#endif
    free(pass);
    return (uint64_t)(uintptr_t)h;
}

// 0 complete, 1 want read, 2 want write, negative error.
int64_t uo_net_tls_handshake(uint64_t handle) {
    if (handle == 0) {
        return -1000;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
    if (h->handshake_done) {
        return 0;
    }
#if defined(UO_NET_APPLE)
    for (;;) {
        OSStatus st = SSLHandshake(h->ctx);
        if (st == errSSLServerAuthCompleted) {
            if (!h->is_server && h->verify) {
                if (uo_net_apple_eval_trust(h) != 0) {
                    return -1;
                }
            }
            continue;
        }
        if (st == noErr) {
            h->handshake_done = 1;
            return 0;
        }
        if (st == errSSLWouldBlock) {
            return h->want == 2 ? 2 : 1;
        }
        h->last_error = (int64_t)st;
        return -1;
    }
#elif defined(UO_NET_OPENSSL)
    int r = h->is_server ? SSL_accept(h->ssl) : SSL_connect(h->ssl);
    if (r == 1) {
        h->handshake_done = 1;
        return 0;
    }
    int e = SSL_get_error(h->ssl, r);
    if (e == SSL_ERROR_WANT_READ) {
        h->want = 1;
        return 1;
    }
    if (e == SSL_ERROR_WANT_WRITE) {
        h->want = 2;
        return 2;
    }
    h->last_error = (int64_t)ERR_peek_last_error();
    return -1;
#endif
}

int64_t uo_net_tls_read(uint64_t handle, uint8_t *out, size_t max_len) {
    if (handle == 0 || out == NULL || max_len == 0) {
        return 0;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
#if defined(UO_NET_APPLE)
    size_t processed = 0;
    h->want = 1;
    OSStatus st = SSLRead(h->ctx, out, max_len, &processed);
    if (processed > 0) {
        return (int64_t)processed;
    }
    if (st == noErr || st == errSSLWouldBlock) {
        return 0;
    }
    if (st == errSSLClosedGraceful || st == errSSLClosedNoNotify || st == errSSLClosedAbort) {
        return -1;
    }
    h->last_error = (int64_t)st;
    return -2;
#elif defined(UO_NET_OPENSSL)
    int r = SSL_read(h->ssl, out, (int)max_len);
    if (r > 0) {
        return (int64_t)r;
    }
    int e = SSL_get_error(h->ssl, r);
    if (e == SSL_ERROR_WANT_READ || e == SSL_ERROR_WANT_WRITE) {
        h->want = e == SSL_ERROR_WANT_WRITE ? 2 : 1;
        return 0;
    }
    if (e == SSL_ERROR_ZERO_RETURN) {
        return -1;
    }
    if (e == SSL_ERROR_SYSCALL && errno == 0) {
        return -1;
    }
    h->last_error = (int64_t)ERR_peek_last_error();
    return -2;
#endif
}

// Returns bytes consumed (>0), 0 when would-block, or -1 on error.
int64_t uo_net_tls_write(uint64_t handle, const uint8_t *data, size_t len) {
    if (handle == 0 || data == NULL || len == 0) {
        return 0;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
#if defined(UO_NET_APPLE)
    size_t processed = 0;
    h->want = 2;
    OSStatus st = SSLWrite(h->ctx, data, len, &processed);
    if (processed > 0) {
        return (int64_t)processed;
    }
    if (st == noErr || st == errSSLWouldBlock) {
        return 0;
    }
    h->last_error = (int64_t)st;
    return -1;
#elif defined(UO_NET_OPENSSL)
    int r = SSL_write(h->ssl, data, (int)len);
    if (r > 0) {
        return (int64_t)r;
    }
    int e = SSL_get_error(h->ssl, r);
    if (e == SSL_ERROR_WANT_READ || e == SSL_ERROR_WANT_WRITE) {
        h->want = e == SSL_ERROR_WANT_WRITE ? 2 : 1;
        return 0;
    }
    h->last_error = (int64_t)ERR_peek_last_error();
    return -1;
#endif
}

int64_t uo_net_tls_pending(uint64_t handle) {
    if (handle == 0) {
        return 0;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
#if defined(UO_NET_APPLE)
    size_t n = 0;
    if (SSLGetBufferedReadSize(h->ctx, &n) != noErr) {
        return 0;
    }
    return (int64_t)n;
#elif defined(UO_NET_OPENSSL)
    return (int64_t)SSL_pending(h->ssl);
#endif
}

void uo_net_tls_shutdown(uint64_t handle) {
    if (handle == 0) {
        return;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
    if (h->closed) {
        return;
    }
    h->closed = 1;
#if defined(UO_NET_APPLE)
    if (h->handshake_done) {
        SSLClose(h->ctx);
    }
#elif defined(UO_NET_OPENSSL)
    if (h->handshake_done) {
        SSL_shutdown(h->ssl);
    }
#endif
}

void uo_net_tls_free(uint64_t handle) {
    if (handle == 0) {
        return;
    }
    UoTls *h = (UoTls *)(uintptr_t)handle;
    uo_net_tls_shutdown(handle);
    uo_net_tls_destroy(h);
}

#else // guarded non-POSIX stubs

uint64_t uo_net_tls_client_new(
    int32_t fd,
    const uint8_t *host,
    size_t host_len,
    uint64_t verify,
    const uint8_t *ca_der,
    size_t ca_len
) {
    (void)fd;
    (void)host;
    (void)host_len;
    (void)verify;
    (void)ca_der;
    (void)ca_len;
    g_uo_net_tls_global_error = -38;
    return 0;
}

uint64_t uo_net_tls_server_new_p12(
    int32_t fd,
    const uint8_t *p12_der,
    size_t p12_len,
    const uint8_t *password,
    size_t password_len
) {
    (void)fd;
    (void)p12_der;
    (void)p12_len;
    (void)password;
    (void)password_len;
    g_uo_net_tls_global_error = -38;
    return 0;
}

int64_t uo_net_tls_handshake(uint64_t handle) { (void)handle; return -38; }
int64_t uo_net_tls_read(uint64_t handle, uint8_t *out, size_t max_len) {
    (void)handle; (void)out; (void)max_len; return -38;
}
int64_t uo_net_tls_write(uint64_t handle, const uint8_t *data, size_t len) {
    (void)handle; (void)data; (void)len; return -38;
}
int64_t uo_net_tls_pending(uint64_t handle) { (void)handle; return 0; }
void uo_net_tls_shutdown(uint64_t handle) { (void)handle; }
void uo_net_tls_free(uint64_t handle) { (void)handle; }

#endif
