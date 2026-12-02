# Installation

## Requirements

HydroForge declares Python `>=3.10` in its package metadata and classifiers for
Python 3.10 through 3.13. The current CI test matrix covers those four Python
versions; the lint/type-check and package-build jobs use Python 3.12.

WNTR is a core dependency with the approved minimum version `wntr>=1.0.0`.
The current worktree's `pyproject.toml` declares that minimum, and provides a
`[docs]` extra for documentation dependencies. These packaging changes are
present in the worktree but uncommitted; no remote CI result is implied.
HydroForge does not bundle an EPANET native library. EPANET execution depends
on WNTR finding a compatible native library installation.

## Install HydroForge

Install the published distribution:

```bash
python -m pip install hydroforge-tools
```

For development from a checkout:

```bash
git clone https://github.com/tomjanus/HydroForge.git
cd HydroForge
python -m pip install -e .
```

Install the development tools with:

```bash
python -m pip install -e ".[dev]"
```

The core dependencies include NumPy, SciPy, pandas, NetworkX, Matplotlib,
PyYAML, SALib, and WNTR. See `pyproject.toml` for the maintained dependency
metadata.

## Optional simulation backends

WNTR is installed with HydroForge. TSNet and TSNetPlus are not declared as
HydroForge extras and need to be installed separately from their upstream
repositories:

```bash
python -m pip install "git+https://github.com/glorialulu/TSNet.git"
python -m pip install "git+https://github.com/tomjanus/TSNetPlus.git"
```

The `ptsnet` extra installs the PTSNET distribution available through its
package index:

```bash
python -m pip install "hydroforge-tools[ptsnet]"
```

For a source checkout, use `python -m pip install -e ".[ptsnet]"`. PTSNET
selected pipe-interior outputs require the
[`tomjanus/ptsnet` development branch](https://github.com/tomjanus/ptsnet/tree/development),
which provides `add_pipe_output` and `interior_results`. Install that branch
when using those outputs:

```bash
python -m pip install "git+https://github.com/tomjanus/ptsnet.git@development"
```

The extra and the development-branch install are not interchangeable for that
feature: the extra requests the published PTSNET distribution, while the
selected-output API is verified in the `tomjanus/ptsnet` development source.

The checked development checkout's package metadata declares `python_requires
>=3.6` but does not declare a NumPy compatibility range; that metadata alone is
not a compatibility guarantee for HydroForge or the optional solver stack. In
the environment checked for this documentation, PTSNET import was blocked
because Numba rejected NumPy 2.5.4 (its import-time message requires NumPy 2.2
or lower). Treat this as an environment-specific incompatibility, and use a
mutually compatible PTSNET, Numba, and NumPy installation.

PTSNET's development
[`environment.yml`](https://github.com/tomjanus/ptsnet/blob/development/environment.yml)
is an upstream reference, not a HydroForge-tested environment. It lists Python
3.9, NumPy 1.23.0, `mpi4py`, MPI-enabled `h5py`, and WNTR 0.5.0; the upstream
[README recommends Conda](https://github.com/tomjanus/ptsnet/tree/development)
to manage dependencies such as OpenMPI. Its Python version differs from
HydroForge's declared `>=3.10` range. The latest NumPy 2.2.6 scratch attempt
imported the updated PTSNET API but did not complete a simulation; PTSNET
stopped at the WNTR 1.5.0 EPANET library path mismatch described in the
[simulation tutorial](tutorials/simulation-examples.md#current-execution-status-and-limitations).
No repair for that mismatch is verified or recommended here.

Missing optional backend packages are detected when that backend is selected.
HydroForge may offer to install a missing backend dependency interactively; the
installation prompt requires an explicit confirmation.

## Build the documentation

From the repository root, install the approved documentation extra and run the
warnings-as-errors build:

```bash
python -m pip install -e '.[docs]'
python -m sphinx -n -W --keep-going -b html docs docs/_build/html
```

The documentation extra supplies Sphinx, MyST, and the Read the Docs theme.
The `[docs]` extra is present in `pyproject.toml` in the current worktree; that
packaging change is uncommitted.
