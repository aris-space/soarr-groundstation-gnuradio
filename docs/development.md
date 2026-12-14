# Development

Build, install, and test setup for gr-soarr.

## Prerequisites

- Visual Studio 2022 (Community or Build Tools)
- `radioconda` conda environment
- GNU Radio 3.10.12 in `radioconda`
- Matching Boost development packages in `radioconda`

## CMake configuration (Windows / radioconda)

[`CMakePresets.json`](../CMakePresets.json) holds the Windows/radioconda
configuration: the `radioconda` configure and build presets use Visual
Studio 2022 (x64), build into `build/` in Release, and derive every path
from the conda env in `CONDA_PREFIX`:

| Cache variable | Value |
|---|---|
| `CMAKE_PREFIX_PATH` | `$env{CONDA_PREFIX}/Library` |
| `CMAKE_INSTALL_PREFIX` | `$env{CONDA_PREFIX}/Library` |
| `GR_PYTHON_DIR` | `$env{CONDA_PREFIX}/Lib/site-packages` |

GNU Radio, MPIR, and the env's Python are found through
`CMAKE_PREFIX_PATH` and GNU Radio's own CMake config.

Conda on Windows keeps GNU Radio under `Library`, which is also where GNU
Radio Companion looks for block definitions
(`Library/share/gnuradio/grc/blocks`), while Python packages live in the
env's `Lib/site-packages`. The install prefix and `GR_PYTHON_DIR` follow
that split; with the env root as prefix instead, the block definitions
would land in a folder GRC never reads.

The preset also turns off CMake's developer warnings: GNU Radio 3.10's
own CMake files use FindBoost and FindPythonInterp, which recent CMake
versions warn about (policies CMP0148, CMP0167) on every configure.

`CONDA_PREFIX` must be set, i.e. CMake — or VS Code — started from the
activated env; otherwise every path resolves to `/Library/...` and
configure fails with "Could not find a package configuration file
provided by Gnuradio":

```powershell
conda activate radioconda
cmake --preset radioconda
cmake --build --preset radioconda
cmake --install build --config Release
```

VS Code's CMake extension uses the presets (`cmake.useCMakePresets:
always` in [`.vscode/settings.json`](../.vscode/settings.json)). If VS Code
is started without the activated env (e.g. from the Start menu), add a
`CMakeUserPresets.json` next to `CMakePresets.json` that names your env —
it is ignored by git:

```json
{
    "version": 6,
    "configurePresets": [
        {
            "name": "radioconda-local",
            "inherits": "radioconda",
            "environment": { "CONDA_PREFIX": "C:/path/to/envs/radioconda" }
        }
    ],
    "buildPresets": [
        {
            "name": "radioconda-local",
            "inherits": "radioconda",
            "configurePreset": "radioconda-local"
        }
    ]
}
```

Then pick **radioconda-local** with *CMake: Select Configure Preset*
(after adding the file, run *Developer: Reload Window* once).

If GNU Radio configure fails on Boost headers, install the matching
development package in the same env:

```powershell
conda activate radioconda
conda install -c conda-forge libboost-devel=1.88.0
```

## Configure, build, install (Windows)

`tools/install_gr_soarr.ps1` is a one-shot clean rebuild script — the
Windows/PowerShell counterpart to `install_gr_soarr.sh` below. It derives
`CMAKE_PREFIX_PATH`/`Gnuradio_DIR`/`MPIR_*` from `$env:CONDA_PREFIX`
instead of hardcoding a path, wipes `build/` before configuring so a stale
cache never blocks reconfiguration, configures/builds/installs, and checks
that `gnuradio.soarr` imports from the install location. Unlike the Linux
script it does **not** delete `build/` afterward — regenerating a Visual
Studio solution is expensive, and it can be reopened or rebuilt
incrementally.

```powershell
conda activate radioconda
.\tools\install_gr_soarr.ps1
```

Options: `-ModuleDir <path>` (default: this script's own repo root),
`-Prefix <path>` (default `$env:CONDA_PREFIX\Library`), `-Python <exe>` (default
the env's own `python.exe`), `-Config <name>` (default `Release`),
`-Generator <name>` (default `Visual Studio 17 2022`), `-Platform <arch>`
(default `x64`), `-PipInstall` (also runs `pip install -r
requirements.txt`, off by default).

To run each step yourself instead, use the presets from
[CMake configuration](#cmake-configuration-windows--radioconda) above.

GNU Radio Companion always uses the **installed** copy: after changing a
block, re-run the install script and restart GRC.

## Running tests

```powershell
conda activate radioconda
pytest .\python\soarr\ -q
```

Tests always run against the checkout's `python/soarr/`, not an installed
copy: [`conftest.py`](../conftest.py) registers that folder as
`gnuradio.soarr` before any test is collected, so no install or
environment change is needed to test an edit.

`.vscode/settings.json` configures Python testing via `pytest`
(`python.testing.pytestEnabled: true`, `pytestArgs: ["python/soarr"]`),
matching [`pytest.ini`](../pytest.ini)'s discovery rules
(`python_files = qa_*.py *_test.py test_*.py`) and the command above —
VS Code's Test Explorer and the command-line invocation agree.
`cmake.ctest.testExplorerIntegrationEnabled: false` keeps CMake Tools'
CTest tree out of the same Testing panel, so it shows pytest only.

### On GitHub

[`.github/workflows/tests.yml`](../.github/workflows/tests.yml) runs the
same `pytest` on a GitHub-hosted Ubuntu runner, in a conda-forge
environment with the GNU Radio and gr-satellites versions radioconda has
(3.10.12, 5.9.0). It runs on every push to `dev` and `release/**`, as an
early warning, and on every pull request into `testing` and `main`; it
can also be started by hand from the Actions tab.

[`.github/workflows/promotion.yml`](../.github/workflows/promotion.yml)
runs only on pull requests into `testing` and `main`. Its job,
`source-branch`, checks where the pull request comes from: into `testing`
only from `release/X.Y.Z`, into `main` only from `testing` (see
[Branches](#branches)). It is a workflow of its own because GitHub counts
a skipped job as passed: as a skipped job on pushes it would let any pull
request through. Both jobs, `pytest` and `source-branch`, are required
status checks on `testing` and `main`, so neither can be merged into
unless all tests pass and the source branch is the right one.

## WSL/Linux one-shot rebuild: `install_gr_soarr.sh`

`tools/install_gr_soarr.sh` is the WSL/Linux counterpart to
`install_gr_soarr.ps1` above (a separate script, not a shared one, since
MSVC's Visual Studio generator needs native PowerShell rather than
bash-over-WSL): it wipes `build-linux/` (and any stale in-source CMake
artifacts) before configuring, runs configure/build/install, verifies the
resulting import origin, then cleans `build-linux/` again (unlike the
Windows script — regenerating a Makefile/Ninja build here is cheap, so
there's no reason to keep it around). It uses `build-linux/` rather than
`build/` so running it on the same checkout as the Windows build never
deletes the Visual Studio build.

It defaults `MODULE_DIR` (the repo location) to its own repo root, resolved
from the script's own location — works with no arguments for a normal
clone:

```bash
./tools/install_gr_soarr.sh
```

Override with `--module-dir <path>` if you're running it against a
different checkout. Other options: `--prefix <path>` (default
`$CONDA_PREFIX` or `/usr/local`), `--python <exe>` (default `python3`),
`--config <name>` (default `Release`), `--sudo-install`, `--pip-install`
(also runs `pip install -r requirements.txt`, off by default).

### Installing from WSL into a Windows checkout

WSL can't use the Windows radioconda. Install GNU Radio inside WSL
instead, together with the Python dependencies (Ubuntu 24.04 blocks
`pip install` into the system Python, so take them from `apt` too):

```bash
sudo apt install gnuradio gnuradio-dev cmake g++ \
    python3-construct python3-yaml python3-pycryptodome python3-pytest \
    gr-satellites
```

With no conda env active, the script
installs into `/usr/local`, which the system `python3` and GNU Radio
Companion already search. Add `--sudo-install` unless you run as root.

Run the script straight from the Windows checkout rather than copying it —
it finds the repo from its own location, so WSL always installs the code
you're editing. A shell alias in `~/.bashrc` makes this one command:

```bash
alias gr-soarr-install='/mnt/c/<path-to-repo>/tools/install_gr_soarr.sh'
```

[`.gitattributes`](../.gitattributes) keeps `*.sh` checked out with LF
line endings even on Windows, so bash can run the script from `/mnt/c`.

**Network USRPs under WSL drop packets.** Streaming from a network USRP
(N200/N210) into WSL2 loses sample packets — UHD prints `D` (dropped
packet / RX sequence error). Measured with UHD's `benchmark_rate` at
400 kS/s over the same link: 574 sequence errors and ~2.2 % of samples
lost in 60 s under WSL2 (mirrored networking), none natively on Windows.
Run USRP flowgraphs natively on Windows (radioconda includes UHD), or pass
a USB network adapter straight into WSL with `usbipd-win` so the Linux
driver handles it instead of the Windows network stack.

## GRC workflow

The 33 blocks are exposed to GNU Radio Companion via
`grc/soarr_*.block.yml`. Example flowgraphs for the full TX and RX chain —
software only and over a PlutoSDR — are in [`examples/`](../examples/); see
its README.

## Dependencies

```powershell
conda activate radioconda
pip install -r requirements.txt
```

From [`requirements.txt`](../requirements.txt):

- `construct` — bitstream parsing (used in `ccsds_reader`, `ccsds_receiver`,
  `sdls_header`, `encapsulation_header`)
- `PyYAML` — `db_client`'s YAML config mode
- `pycryptodome` — SDLS encryption/authentication
- `numpy` — used directly by `acquisition_idle_sequencer`, `ccsds_receiver`,
  `cltu_deframer`, `data_creator` (also a GNU Radio dependency, so normally
  already present via `radioconda`)
- `pytest` — test framework

GNU Radio itself is not installed via this file — install it through
`radioconda`/conda instead.

The TM chain also needs [gr-satellites](https://github.com/daniestevez/gr-satellites)
5.x (tested with 5.9.0), a GNU Radio module rather than a pip package: its
`encode_rs`/`decode_rs` blocks do the CCSDS Reed-Solomon coding
(RS(255,223), dual basis, interleaving). radioconda includes it
(conda-forge package `gnuradio-satellites`); on Ubuntu it is the
`gr-satellites` apt package. [`qa_tm_reed_solomon.py`](../python/soarr/tm/qa_tm_reed_solomon.py)
pins the behaviour the TM chain relies on and is skipped where
gr-satellites is missing; the TC chain does not use it.

### Type stubs for VS Code

`pmt` and GNU Radio's `gr`, `blocks`, `digital` and `pdu` are compiled
modules (`.pyd`/`.so`). Pylance reads source code only, so without stubs
it reports every call into them as an unknown attribute
(`reportAttributeAccessIssue`, e.g. `"intern" is not a known attribute
of module "pmt"`), although the code runs. Generate stubs once per
environment into `typings/`, where Pylance looks for them by default:

```powershell
conda activate radioconda
pip install pybind11-stubgen
pybind11-stubgen pmt gnuradio.gr gnuradio.blocks gnuradio.digital gnuradio.pdu -o typings
```

The `ERROR` lines it prints about C++ types such as `gr::message` are
harmless: those few functions just get no exact type. Regenerate the
stubs after updating GNU Radio. `typings/` is not committed: the stubs
come from the local GNU Radio version.

## Branches

```
feature/<topic> ──PR──▶ dev ──branch──▶ release/X.Y.Z ──PR──▶ testing ──PR──▶ main ──tag──▶ vX.Y.Z
```

| Branch | Holds | Changes arrive |
|---|---|---|
| `dev` (default) | Day-to-day integration | Direct commits for small changes, or a pull request from a `feature/<topic>` branch |
| `release/X.Y.Z` | One release candidate, frozen, so `dev` can take new work while it is validated | Cut from `dev` at the version bump; afterwards only lab fixes, cherry-picked from `dev` |
| `testing` | The state being validated in the lab (USRP, both PLOP modes) before a release | Pull request from a `release/X.Y.Z` branch only |
| `main` | Released states only; every merge is tagged `vX.Y.Z` and gets a GitHub release | Pull request from `testing` only |

`main` and `testing` are protected: no direct or force pushes, no
deletion, for admins too. Pull requests need no approving review, but
open review conversations must be resolved before merging. A problem found
on `testing` is fixed on `dev` and cherry-picked onto the release branch,
so fixes never exist only on `testing` or `main`.

Open bugs, design questions, and test gaps are tracked as
[GitHub issues](https://github.com/aris-space/soarr-groundstation-gnuradio/issues).

## Releases

Commits and pushes to `dev` never change the version. The version changes
once per release, following [Semantic Versioning](https://semver.org/):

| Since the last release | Next version |
|---|---|
| Bug fixes only | `X.Y.Z+1` (patch) |
| New blocks or features, nothing breaks | `X.Y+1.0` (minor) |
| Something that worked before stops working: a renamed or removed GRC parameter or public method, a configuration now refused | `X+1.0.0` (major) |

The version lives only in the top-level `CMakeLists.txt`. A tag `vX.Y.Z`
maps to `VERSION_MAJOR=X`, `VERSION_API=Y`, `VERSION_PATCH=Z`;
`VERSION_ABI` stays `0`, since this module has no compiled library.

To release:

1. On `dev`, bump the version in one commit, e.g.
   `build: bump version to 2.0.0`, and push it.
2. Cut `release/X.Y.Z` from that commit and push it. A pull request
   follows its branch, so a PR straight from `dev` would take in
   everything committed to `dev` while it is open; the release branch
   keeps the candidate fixed while `dev` moves on.
3. Open a pull request `release/X.Y.Z` → `testing` and validate that
   state in the lab (USRP, both PLOP modes). A fix is committed to
   `dev` and cherry-picked onto `release/X.Y.Z`, which updates the PR.
   Merge it with a merge commit, so `testing` keeps the same commits
   (squashing would collapse them, rebasing would give them new hashes).
4. Open a pull request `testing` → `main` and merge it the same way.
5. Tag the merge commit on `main` as `vX.Y.Z` and publish a GitHub
   release for the tag. Its notes list the commits since the previous
   tag, grouped by type (`feat`, `fix`, …), with breaking changes first.
   Then delete `release/X.Y.Z`.

## Commit message hook

Commit messages follow the Conventional Commits structure documented in
[coding-standards.md](coding-standards.md#commit-messages), enforced by a
`commit-msg` hook at `tools/git-hooks/commit-msg`. One-time setup per clone:

```
git config core.hooksPath tools/git-hooks
```

## Coding standards

Naming, message-handler error handling, docstring/PMT-shape, and commit
message rules for writing or modifying blocks:
[coding-standards.md](coding-standards.md).
