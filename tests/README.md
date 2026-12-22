# Tests

`test_site.py` checks the whole site end to end: it starts `fake_immich.py` (a stand-in for
Immich's API serving an invented library: people Alice and Bob, generic places, grey generated
pictures, nothing from a real library), runs the real builder on it, serves the result with the
real nginx config, and checks the data, the web server and the site in a headless browser, on a
desktop and a phone screen.

    pip install pillow playwright
    python3 -m playwright install --with-deps chromium
    sudo apt install nginx            # only the program is needed; it need not be running
    python3 tests/test_site.py        # prints each check; exit status 0 if all passed

`FAKE_IMMICH_VERSION=4 python3 tests/test_site.py` makes the fake behave like Immich 4 where its
API differs from Immich 3 (album owners, the album list, albums without assets); GitHub runs both.
`KEEP_TMP=1 python3 tests/test_site.py` keeps the temporary folder (data, logs, nginx config).
GitHub runs the same test on every push (`.github/workflows/test.yml`).

To test a new feature or a fix, add a case to the invented library in `fake_immich.py` and a
check to `test_site.py`.
