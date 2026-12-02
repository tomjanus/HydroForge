# Documentation source map

The public Sphinx site starts at [index.md](index.md). From the repository
root, install the documentation extra and build with warnings treated as
errors:

```bash
python -m pip install -e '.[docs]'
python -m sphinx -n -W --keep-going -b html docs docs/_build/html
```

Detailed guides retained as Markdown sources:

- [Uncertainty-to-simulation workflow](uncertainty-to-simulation.md)
- [Sampling strategies, dependence, and objective-specific guidance](sampling-strategies.md)

Repository-internal agent guidance and the Stage 4 closeout audit are not part
of the rendered site.
