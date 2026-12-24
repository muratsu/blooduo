# classicuo.mp3

Port of the MP3Sharp (MPEG-1/2/2.5 Layer III) decoder needed for ClassicUO music.

## Files

| File | Responsibility |
| --- | --- |
| `bitstream.blood` | Frame header/sync scanner (ID3v2/ID3v1 skipping), frame body bit reader, Layer III bit reservoir. |
| `huffman.blood` | Huffman decode tree walk, linbits/escape and quad sign decoding. |
| `huffman_tables.blood` | Flattened MP3Sharp `ValTab0..33` trees and table metadata. |
| `tables.blood` | Layer III scalefactor/Huffman/stereo/window/DCT tables and header bitrates/frequencies. |
| `synthesis.blood` | Polyphase synthesis filter bank (`SynthesisFilter`). |
| `layer3.blood` | Layer III side info, scalefactors (MPEG-1/LSF), dequantization, joint stereo, reordering, antialias, hybrid IMDCT/overlap-add, output frame assembly. |
| `decoder.blood` | Public `decode` / `try_decode` / `decode_pcm16`, `Audio`, seekable `PcmStream`, `Error`. |
| `streaming.blood` | `StreamDecoder`: incremental frame-at-a-time MP3 decoder (`open`, `read`, `rewind`, `decoded_frames`, `is_eof`, `open_file`) that holds only one frame of pending PCM. |
| `adapter.blood` | `Mp3MusicStream` / lazy `Mp3StreamingMusicStream` implementing `classicuo.io.MusicStream`, `open_streaming_file`, `decode_file` / `decode_file_pcm16` using `std.sys.Fs`. |
| `mp3_tests.blood` | Fixture, hash, stream, adapter, header/scanner and malformed/truncated tests. |
| `fixtures/` | Small generated MP3 fixtures plus a 32-frame excerpt of MP3Sharp's `sample.mp3`, with reference PCM hashes obtained from MP3Sharp. |

## API

- `decode(raw: [u8]) -> Audio fails { Error }` / `try_decode(raw) -> Option<Audio>` decodes a complete MP3 byte image. Output PCM is always interleaved stereo signed 16-bit little-endian, matching MP3Sharp `Buffer16BitStereo` (including its mono quirk: frame 0 is left-only and later frames are doubled).
- `Audio`: `sample_rate()`, `channels()` (source), `output_channels()`, `source_channel_count()`, `pcm16()`, `pcm_len()`, `frame_count()`, `mp3_frame_count()`, `duration_ms()`, `into_stream()`.
- `PcmStream`: `new`, `new_pcm`, `len`, `position`, `sample_rate`, `channels`, `output_channels`, `frame_count`, `seek`, `rewind`, `read`.
- `StreamDecoder`: incremental frame parser/decoder with `open(raw)`/`open_file(path)`, `read`, `rewind`, `sample_rate`, `source_channel_count`, `decoded_frames`, `position`, `is_eof`, `error`. Output PCM is bit-exact with `decode`; only the current frame is buffered.
- `decode_file` / `decode_file_pcm16`, `Mp3MusicStream` and the lazy `Mp3StreamingMusicStream` (`open`, `frequency`, `read`, `rewind`, `close`) integrate with ClassicUO's music stream contract without modifying other packages.

## Verification

From the workspace root:

```sh
blood check packages/mp3
blood test packages/mp3
blood lint packages/mp3
```

All fixtures are bit-exact against the C# MP3Sharp reference decoder (PCM MD5). The full 5,925-frame upstream `sample.mp3` (27,302,400 PCM bytes, MD5 `ced52e7be8dfcb633f2d5ca17c3ed01b`) was also verified bit-exact against the same reference; the checked-in 32-frame excerpt keeps the test suite fast.
