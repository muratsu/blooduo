# classicuo.netio

Real TCP and WebSocket client transports for the `classicuo.network` port, with
loopback helpers and drivers for `NetClient`, `TcpSocketWrapper` and
`SocketStateModel`.

## Why a bridge?

`classicuo.network.SocketAdapter` is a Blood `trait`. Blood traits are strictly pure
(they cannot declare `needs`), so an `impl SocketAdapter` cannot make OS socket calls.
This package splits the layers:

- `TcpTransport` / `WebSocketTransport` own real descriptors and expose
  capability-bearing methods (`needs { std.sys.Net, ... }`).
- `StagedSocketAdapter` implements `SocketAdapter` purely, moving pre-staged bytes and
  connection outcomes.
- `TcpNetClient` / `TcpSocketDriver` pump bytes between the real transport and the
  staging adapter, driving the unmodified `classicuo.network` state machines.

## API

### TCP transport (`tcp_transport.blood`)

| Item | Purpose |
|---|---|
| `TcpTransport.new()` | Fresh disconnected transport |
| `connect(host, port)` | Resolve IP literal or DNS (prefers IPv4), dial `127.0.0.1`/IPv4/IPv6, set non-blocking |
| `send(data)` | Append to outbox and pump non-blocking `send_from` until drained/`EAGAIN` |
| `flush_writes()` | Resume a partial outbox write |
| `pending_write_len()` | Bytes still queued in the outbox |
| `read(buffer)` | Non-blocking `recv_upto`: `.Data`, `.Empty` (`WouldBlock`), `.Disconnected` (EOF), `.Error(code)` |
| `wait_readable(timeout_ns)` / `wait_writable(timeout_ns)` | `std.sys.Poll` readiness helpers |
| `disconnect()` / `dispose()` | Half-close + close; close without half-close (idempotent) |
| `local_ip()` / `local_port()` / `peer_port()` | Endpoint metadata (`Some(loopback)` for loopback peers) |
| `map_io_error` / `map_errno` | Map `IoError`/errno to `SocketErrorCode` (`ConnectionReset`, `NotConnected`, `SocketError`) |

`TcpTransport` stores its descriptor as a raw `i32` internally and converts it back to
a linear `std.os.Fd` when closing. Call `disconnect()` or `dispose()` before dropping it.

### Drivers

- `TcpNetClient` (`net_client_driver.blood`): `load`, `initialize_encryption`,
  `enable_compression`, `connect`, `send` (queue + login/game encryption), `flush`
  (dequeue into adapter, real write, feed failure back into NetClient), `collect_available_data`
  (real read, decrypt/Twofish-MD5 + Huffman decode), `wait_readable`, `disconnect`, `dispose`.
- `TcpSocketDriver` (`socket_driver.blood`): same loop for `TcpSocketWrapper` +
  `SocketStateModel`, including `Connected`/`Disconnected`/`Error` events.
- `WsNetClient` (`ws_net_client_driver.blood`): drives `NetClient` over
  `WebSocketTransport` (`connect_start`/`finish_connect` or blocking `connect`, login/game
  encryption, Huffman compression, binary frames, statistics and events).

### WebSocket transport (`ws_transport.blood`)

RFC 6455 client over `TcpTransport`:

- `connect_start(host, port, path)` sends the HTTP/1.1 Upgrade request (random 16-byte
  `Sec-WebSocket-Key`); `finish_connect()` validates `101` and
  `Sec-WebSocket-Accept = base64(SHA-1(key + GUID))`.
- `connect(host, port, path)` combines both. Single-threaded callers/tests use
  `connect_start` + drive the server + `finish_connect`.
- `send(data)` emits a masked binary frame; `read(buffer)` decodes server binary frames,
  reassembles continuations, ignores text, auto-answers Ping with Pong, and echoes Close.
- `encode_websocket_frame(payload, opcode, mask)` is the pure frame encoder.
- Close/EOF surfaces as `.Disconnected`; oversized (> 1 MiB) frames fail
  `.Error(.MessageSize)`; malformed handshakes/frames fail `.Error(.SocketError)`.

### Loopback helper (`loopback.blood`)

`LoopbackServer.start()` binds `127.0.0.1:0`, exposes `port()`, `address()`, blocking
`accept()`, non-blocking `try_accept()`, and `stop()`. Helpers `loopback_read_exact`
and `loopback_write_all` operate on accepted blocking sockets. No test touches an
external network.

## Tests

Run from the workspace root:

```sh
blood check packages/netio
blood test packages/netio
blood lint packages/netio
```

Suites:

- `tcp_transport_tests.blood`: real loopback connect, framed bytes, EOF, refused connect,
  DNS `localhost`, error mapping.
- `net_client_driver_tests.blood`: UO ping packet framing through `NetClient`, queue and
  statistics assertions, login crypt send, game Twofish-MD5 + Huffman send/recv,
  refused connect and peer EOF events.
- `socket_driver_tests.blood`: `TcpSocketWrapper`/`SocketStateModel` loopback flow,
  peer close propagation, refused connect, pure staged adapter behavior.
- `ws_transport_tests.blood`: RFC 6455 masked-frame vector, real HTTP upgrade handshake,
  binary send/recv, fragmented messages, ping/pong, text ignore, close, bad accept,
  oversized header rejection, subprotocols/redirects/proxy/permessage-deflate. Native
  `wss://` SecureTransport/OpenSSL loopback handshake tests are intentionally opt-in
  manual checks outside `blood test` so the default suite cannot trigger a macOS
  Keychain prompt. Test identities use `kSecImportToMemoryOnly` when invoked manually.

## Platform notes and limitations

- Uses `std.sys.Net`, `std.sys.Dns`, `std.sys.Poll`, `std.sys.Random` layers; no package
  `ffi`/`allow_ffi` declaration is needed because the standard library wraps libc/Winsock.
  macOS (kqueue), Linux (epoll), and Windows (WSAPoll) are covered by `std.sys.Poll.Live`;
  WASM has no sockets (`std.sys.Net.Live` fails `ENOSYS`, mapped to `.SocketError`).
- `TcpTransport.connect` dials through the blocking `std.sys.Net.connect` with no timeout
  parameter and then switches the socket non-blocking. `std.sys.Net` does not expose
  `getsockname`, so `local_ip()` only reports the loopback value for loopback peers and
  otherwise returns `.None` (NetClient then falls back to its loopback default).
- Partial non-blocking writes stay in the outbox; poll with `wait_writable` and call
  `flush_writes` / driver `flush` again until `pending_write_len() == 0`.
- WebSocket is plain `ws://` only (no TLS/`wss://`, no proxies, cookies, redirects,
  subprotocol negotiation or permessage-deflate). For `wss://`, the dependency plan is to
  add Blood `pkg/http` (WebSocket client) plus `pkg/http/tls`/`pkg/tls.io`, or wrap
  `TcpTransport` in `pkg/tls.io` before RFC 6455 framing. Masking keys come from a
  splitmix64 stream seeded from the random handshake nonce rather than a fresh OS random
  draw per frame.
