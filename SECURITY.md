# Security policy

FreeFall sees the screen and controls the mouse and keyboard, so security reports matter a lot to us.

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately on GitHub:
[Security → Report a vulnerability](https://github.com/ShaharElhadad/FreeFall/security/advisories/new).

Include what you found, how to reproduce it, and what an attacker could do with it. You will get a
first answer within a few days. Once a fix is released, you are credited in the advisory unless you
prefer otherwise.

## In scope

- A web page, document, app or message that makes an agent act outside what the user asked
  (prompt injection that bypasses confirmations or blocked apps).
- Ways around the safety defaults: Esc to stop, confirmations, blocked apps, password fields.
- The MCP server accepting connections from other machines or other users.
- API keys leaving the Windows Credential Manager / macOS Keychain, or being written to disk or logs.
- Screenshots or audio written to disk.
- The updater or installer running code that is not an official FreeFall release.

## Supported versions

Only the latest release gets security fixes.
