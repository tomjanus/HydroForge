# User-defined model tutorial

This example shows the generic mapping seam for a small Python model. The
model and its arithmetic are illustrative; no water-network simulation or
scientific conclusion is involved.

Run it from the repository root after installing HydroForge:

```bash
PYTHONPATH=src python examples/tutorials/user_defined_model.py
```

The script defines one uncertain parameter, generates a seeded Monte Carlo
design, clones a plain dictionary for each scenario, applies the sampled value,
and runs a caller-supplied callable. It prints each scenario identifier, input
value, and returned value. The seed makes the generated design reproducible
with the same software environment.

The example source is shown below:

```{literalinclude} ../../examples/tutorials/user_defined_model.py
:language: python
```

`GenericModelMapper` does not infer a model's parameters or run a simulator. The
caller supplies the clone, apply, and run functions. For supported WNTR and
transient-backend mappings, see the
[uncertainty-to-simulation guide](../uncertainty-to-simulation.md).
