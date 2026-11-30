"""Shared helpers for latent Gaussian correlation matrices.

This module is the single source of truth for the numerical rules applied to
the latent correlation matrices used by the Gaussian copula.  The validation
and tolerance helpers are shared by the specification validation layer
(``hydroforge.uncertainty.specification``) and the runtime sampling layer
(``hydroforge.sampling``), so acceptance tolerances stay consistent.

The tolerance is dimension-scaled machine precision, as documented in the
Stage 4 specification: for a ``d x d`` matrix it is on the order of
``100 * eps * d * max(1, ||R||_2)``.  Matrices with materially negative
eigenvalues are rejected; only roundoff-scale negative eigenvalues (within
the tolerance) are accepted.

The factorization helper (``latent_correlation_factor``) is used for Sobol
transforms, where the latent Gaussian draw is constructed from a factor.
Monte Carlo sampling retains NumPy's ``multivariate_normal`` with the
validated covariance matrix and does not use this factorization, so the two
paths are not claimed to be identical.
"""

from __future__ import annotations

from typing import Any

import numpy as np


def latent_correlation_tolerance(matrix: Any) -> float:
    """Return the acceptance tolerance for ``matrix``.

    Parameters
    ----------
    matrix
        A square (or array-like) matrix.  Its 2-norm scales the tolerance.

    Returns
    -------
    float
        The dimension-scaled machine-precision tolerance.
    """
    arr = np.asarray(matrix, dtype=float)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] == 0:
        raise ValueError("correlation matrix must be a non-empty square matrix")
    d = int(arr.shape[0])
    eps = float(np.finfo(float).eps)
    norm2 = float(np.linalg.norm(arr, 2))
    return 100.0 * eps * d * max(1.0, norm2)


def validate_latent_correlation(matrix: Any) -> np.ndarray:
    """Validate a latent correlation matrix.

    Returns the matrix as a finite ``float`` ndarray.  Raises ``ValueError``
    with a path-neutral message when the matrix is invalid.  Only
    roundoff-scale negative eigenvalues (within the tolerance) are accepted.

    Parameters
    ----------
    matrix
        Candidate correlation matrix.

    Returns
    -------
    numpy.ndarray
        The validated matrix.

    Raises
    ------
    ValueError
        If the matrix is not square, contains non-finite values, has entries
        outside ``[-1, 1]``, a non-unit diagonal, is asymmetric, or has a
        materially negative eigenvalue.
    """
    try:
        arr = np.asarray(matrix, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("correlation entries must be numbers") from exc
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] == 0:
        raise ValueError("correlation matrix must be a non-empty square matrix")
    if not np.all(np.isfinite(arr)):
        raise ValueError("correlation entries must be finite")
    tol = latent_correlation_tolerance(arr)
    if np.any(arr < -1.0 - tol) or np.any(arr > 1.0 + tol):
        raise ValueError("correlation entries must lie in [-1, 1]")
    if np.any(np.abs(np.diag(arr) - 1.0) > tol):
        raise ValueError("correlation matrix must have a unit diagonal")
    if np.any(np.abs(arr - arr.T) > tol):
        raise ValueError("correlation matrix must be symmetric")
    sym = (arr + arr.T) / 2.0
    try:
        eigvals = np.linalg.eigvalsh(sym)
    except np.linalg.LinAlgError as exc:
        raise ValueError("correlation matrix must be positive semidefinite") from exc
    if float(eigvals.min()) < -tol:
        raise ValueError("correlation matrix must be positive semidefinite")
    return np.asarray(arr, dtype=float)


def latent_correlation_factor(matrix: Any) -> np.ndarray:
    """Return a factor ``L`` such that ``L @ L.T`` reproduces ``matrix``.

    The factor is derived from the eigendecomposition of the (symmetrized)
    matrix.  Roundoff-scale negative eigenvalues accepted by
    :func:`validate_latent_correlation` are clipped to zero before the square
    root is taken.  This factor is used for Sobol transforms; Monte Carlo
    sampling retains NumPy's ``multivariate_normal`` and does not use it.
    Materially invalid matrices are rejected by validation.

    Parameters
    ----------
    matrix
        A validated (or candidate) latent correlation matrix.

    Returns
    -------
    numpy.ndarray
        A ``d x d`` matrix satisfying ``L @ L.T == matrix`` up to roundoff.
    """
    arr = validate_latent_correlation(matrix)
    sym = (arr + arr.T) / 2.0
    tol = latent_correlation_tolerance(sym)
    w, v = np.linalg.eigh(sym)
    if float(w.min()) < -tol:
        raise ValueError("correlation matrix must be positive semidefinite")
    w = np.where(w < 0.0, 0.0, w)
    return v * np.sqrt(w)
