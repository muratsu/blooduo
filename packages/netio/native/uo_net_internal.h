#ifndef UO_NET_INTERNAL_H
#define UO_NET_INTERNAL_H
#include <stdint.h>
#include <stddef.h>
uint64_t uo_net_tls_server_new_p12(
    int32_t fd,
    const uint8_t *p12_der,
    size_t p12_len,
    const uint8_t *password,
    size_t password_len
);
int64_t uo_net_tls_handshake(uint64_t handle);
int64_t uo_net_tls_read(uint64_t handle, uint8_t *out, size_t max_len);
int64_t uo_net_tls_write(uint64_t handle, const uint8_t *data, size_t len);
void uo_net_tls_shutdown(uint64_t handle);
void uo_net_tls_free(uint64_t handle);
#endif
