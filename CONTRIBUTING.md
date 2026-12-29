# Build, test and contribute

Use a Windows x64 machine with Python 3.12. Run these commands in PowerShell at the repository root. The front end is already built. You need Node.js and Git only to change the browser bundles.

## Run from source

~~~powershell
py -3.12 -m venv .venv
$python = Join-Path $PWD '.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
$env:OPEN_TUTOR_DATA_DIR = Join-Path $env:TEMP ('opentutor-dev-' + [guid]::NewGuid())
& $python -B -X utf8 server.py
~~~

Open the loopback URL printed by the server. It starts at `http://127.0.0.1:8766/` and tries the next available port. For a dedicated app window, run `desktop.py` instead. To restrict a development process to offline playback set `$env:OPEN_TUTOR_PROVIDER = 'offline'` before starting the app. No CLI login is necessary for the samples and test suite.

## Test

~~~powershell
& $python -m pip install playwright==1.64.0
& $python -m playwright install chromium
& $python -B -X utf8 -m unittest discover -s tests -v
~~~

Tests use generated fixtures, simulated provider responses and temporary storage. The browser tests require Playwright and Chromium. Before a release, verify a fresh installation without a configured provider, a cancelled login, reload during setup, disconnection with a stale second tab, duplicate course detection, and offline export. Use non-sensitive examples for any manual live CLI checks. They can consume quota.

## Rebuild the browser bundles

~~~powershell
Push-Location integrations
npm ci
$repo = Join-Path $env:TEMP ('grind-' + [guid]::NewGuid())
git clone https://github.com/SenmuuuuW/dsh-grind.git $repo
git -C $repo checkout --detach 19899649ffbdd9bc1f165e1723f4f9cca903969b
npm run build -- $repo
Pop-Location
~~~

The build script checks the upstream commit and excludes cloud voice and host-specific portrait assets. For changes limited to the player or offline export, run `npm run player` inside `integrations/`. Commit the adapter and the rebuilt bundles together.

## Produce a Windows release

Use a clean build environment with the pinned dependencies in `requirements.txt`.

~~~powershell
& $python -m PyInstaller --noconfirm OpenTutor.spec
& $python -B -X utf8 release.py
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\OpenTutor.exe
~~~

The release script reads `dist/OpenTutor.exe`, uses an explicit list of source files, adds runtime license notices, verifies every member and writes the ZIPs and `SHA256SUMS.txt` to `dist/`. Passing `--exe` or `--out` selects other build paths. Keep the manifest current when adding files. A rebuilt EXE can have a different hash from a published build. Compare a downloaded archive with the checksum for its own release.

## Project map

| Module | Responsibility |
| --- | --- |
| `desktop.py`, `server.py` | Window lifetime, loopback server, request checks and classic UI |
| `config.py`, `connections.py` | Provider choice, pending login, local authorization and disconnection |
| `subscription.py`, `antigravity.py` | Official CLI adapters, sanitized responses and quota windows |
| `materials.py`, `lecturer.py` | Local extraction, OCR, lesson structure and reference validation |
| `studio.py`, `store.py` | Jobs, transient teaching inputs, local lessons, quizzes and review |
| `static/`, `integrations/` | UI, classroom player, offline export and Grind integration |
| `tests/` | Unit, browser and integration tests |

Keep issues and patches focused. Use a synthetic document or a minimal example. Do not commit your data folder, authentication files, private course content or raw diagnostic output.
