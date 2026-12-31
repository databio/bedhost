"""vitals: the lab's two health routes, ``/health/live`` and ``/health/ready``.

Vendored byte-for-byte into each app (``scripts/vendor-vitals.sh``);
never edit a vendored copy. Change it here and re-vendor.

- ``vitals.routes``: ``Health``, which builds the FastAPI router.
- ``vitals.probe``: the container check, standard library only.

Shape: MicroProfile Health 4.0.1. Both routes answer 200 when UP, 503 when
DOWN, 500 when the check itself could not run, with
``{"status": "UP"|"DOWN", "checks": [{"name": ..., "status": ...}]}``.
"""

__version__ = "0.1.0"
