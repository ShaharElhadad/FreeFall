# Contributing to FreeFall

Thank you for helping. Bug reports, ideas, translations and code are all welcome.
Please follow the [Code of Conduct](CODE_OF_CONDUCT.md), and report security problems privately
as described in [SECURITY.md](SECURITY.md).

## Before you start

- For anything larger than a small fix, open an issue first so we can agree on the approach.
- Run the tests: `pip install -e ".[dev]"` then `python -m pytest -q --ignore=tests/windows`
  (the tests in `tests/windows` need a real Windows desktop and run on CI).
- Keep the safety defaults: confirmations, blocked apps, the visible indicator and Esc to stop.
- Interface text lives in `freefall/locales/*.json`; add every new key to all languages.

## License of contributions (Contributor License Agreement)

FreeFall is licensed under the GNU AGPL-3.0. So that the project can also offer a commercial license
to organisations that cannot use the AGPL (which funds the work), contributions are accepted under
this agreement. By opening a pull request you confirm that:

1. The contribution is your own original work, or you have the right to submit it.
2. You license it to everyone under the AGPL-3.0, like the rest of FreeFall.
3. You also grant the FreeFall maintainer a perpetual, worldwide, non-exclusive, royalty-free,
   irrevocable license to use, modify, sublicense and distribute your contribution under other
   license terms, including commercial ones, as part of FreeFall.
4. You keep the copyright to your contribution, and you may use it however you like.

If you cannot agree to point 3, say so in the pull request and we will talk.

The name and logo are covered by the [trademark policy](TRADEMARKS.md).
