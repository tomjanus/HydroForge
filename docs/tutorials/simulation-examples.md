# Water-network simulation examples

These are integration examples, not validation benchmarks. Run commands from
the HydroForge repository root. They use the Net1 EPANET input file included
in the repository and save figures to a temporary path by default.

## WNTR static uncertainty

WNTR is installed as a HydroForge core dependency. Install HydroForge in
editable mode, then run the script:

```bash
python -m pip install -e .
PYTHONPATH=src python examples/wntr_static_uncertainty.py
```

Optionally choose the figure path:

```bash
PYTHONPATH=src python examples/wntr_static_uncertainty.py \
  --output /tmp/wntr_static_uncertainty.png
```

The script loads `tests/base_networks/Net1.inp`, defines uncertain pipe
diameter and initial status plus a sensor-noise parameter, samples a small
Latin-hypercube design, and runs each realization through the WNTR mapper. It
then saves and reloads one realization and writes a figure comparing raw
pipe-flow output with sensor-processed flow. The number of scenarios is a
demonstration setting in the script, not a recommended budget.

Links: [Python script](https://github.com/tomjanus/HydroForge/blob/main/examples/wntr_static_uncertainty.py)
and [Jupyter notebook](https://github.com/tomjanus/HydroForge/blob/main/examples/wntr_static_uncertainty.ipynb).
To open the notebook, install Jupyter separately (it is not a HydroForge core
dependency), then run `jupyter lab examples/wntr_static_uncertainty.ipynb` from
the repository root.

Interpret the two panels as the same model output before and after the
configured measurement model. The gap between them demonstrates the effect of
the specified sensor processing; it is not a comparison against observations
or a statement about hydraulic accuracy. Flow and time units follow the input
model's options.

## PTSNET dynamic uncertainty

PTSNET is optional. For selected pipe-interior measurements, use the
`tomjanus/ptsnet` development branch, whose source provides `add_pipe_output`
and `interior_results`:

```bash
python -m pip install -e ".[ptsnet]"
python -m pip install \
  "git+https://github.com/tomjanus/ptsnet.git@development"
PYTHONPATH=src python examples/ptsnet_dynamic_uncertainty.py
```

The example has optional `--output PATH` and `--realization DIRECTORY`
arguments. The latter preserves a realization bundle; without it, the script
uses a temporary bundle. It also runs in a temporary working directory so the
PTSNET workspace and EPANET report do not appear in the repository. Open the
[Python script](https://github.com/tomjanus/HydroForge/blob/main/examples/ptsnet_dynamic_uncertainty.py)
or [Jupyter notebook](https://github.com/tomjanus/HydroForge/blob/main/examples/ptsnet_dynamic_uncertainty.ipynb)
from the repository.

To launch the PTSNET notebook from the repository root, install Jupyter
separately and run:

```bash
jupyter lab examples/ptsnet_dynamic_uncertainty.ipynb
```

The intended figure compares raw and sensor-processed flow at one selected
interior pipe location across realizations and time. It does not show the full
interior mesh history, and its values use the model's units. The example's
synthetic uncertain inputs and sensor settings are demonstration choices, not
calibrated values or validated results.

### Current execution status and limitations

The latest recorded PTSNET attempt used a temporary environment with NumPy
2.2.6. The updated development source contains both `add_pipe_output` and
`interior_results`; the PTSNET module/API imported in that scratch environment,
but this was not a completed simulation. Execution stopped before simulation:
PTSNET requested `wntr/epanet/Linux/libepanet.so`, which is absent from the
installed WNTR 1.5.0 layout (`libepanet/linux-x64/libepanet2.so`). No PTSNET
simulation result was produced. Do not interpret the example figure as
available from that attempt, and do not infer a repair from the path difference.

The default project environment also has NumPy 2.5.4 with Numba 0.61.2, an
incompatible combination that prevents PTSNET import. The project does not
provide a verified PTSNET/NumPy/Numba compatibility matrix or a verified repair
for either blocker. Check the installed solver stack before running; the
development-branch API being present does not establish that the simulation
runtime is usable.

The PTSNET development branch's
[`environment.yml`](https://github.com/tomjanus/ptsnet/blob/development/environment.yml)
is an upstream reference environment: it lists Python 3.9, NumPy 1.23.0,
`mpi4py`, and MPI-enabled `h5py` (`h5py>=2.9=mpi*`), as well as WNTR 0.5.0.
The [PTSNET README](https://github.com/tomjanus/ptsnet/tree/development)
recommends Conda to manage dependencies such as OpenMPI. These are upstream
environment recommendations, **not a verified HydroForge compatibility
matrix**. HydroForge declares Python `>=3.10`, so the reference environment's
Python 3.9 does not match HydroForge's declared range. No successful
HydroForge/PTSNET simulation in that reference environment is claimed.

For general backend requirements and the distinction between the `ptsnet`
extra and the development branch, see [installation](../installation.md).
