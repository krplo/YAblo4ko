---
name: C engine quirks
description: Constraints for snake/engine.c (C port of the search) on Replit
---
- Do not use __thread/pthread in engine.c: the nix `cc` links a newer glibc than Python's, and TLS/pthread symbols fail to load (GLIBC_ABI_GNU2_TLS / GLIBC_ABI_DT_X86_64_PLT). Thread safety comes from loading one copy of the .so per thread instead.
**Why:** gunicorn gthread workers run concurrent requests; C globals would be shared.
**How to apply:** keep engine.c free of TLS/pthread; keep Python and C evaluation identical (test_cengine.py), C is what actually plays.

- Long simulator runs must live inside the workspace (e.g. a gitignored `.sim/` dir) and run with keep-alive: `/tmp` copies and background jobs were wiped when the workspace slept overnight.
- Per-thread .so copies must get a unique file name per load (counter), not the thread ident: idents are reused after a thread exits, and overwriting a still-mapped .so segfaults the process. The Flask dev server (new thread per request) crashed this way; gunicorn gthread pools hid it.
