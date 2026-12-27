# Security policy

## Report a vulnerability

Please do not open a public issue. Use [private vulnerability reporting](https://github.com/Boobalamurugan/echo-echo/security/advisories/new) and include the version, your system, and the steps to reproduce the problem.

Fixes are made on the latest version of `main`.

## What to expect from the app

- Audio and transcripts are processed and stored locally. They are not encrypted on disk.
- Models and the optional GPU runtime are downloaded over HTTPS and checked against pinned SHA-256 hashes.
- The inference process is separate from the interface for stability. It is not a security sandbox.
- On X11, any app you run can read the clipboard and keyboard input. That is how X11 works.
