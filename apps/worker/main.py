"""Worker composition root.

The durable queue is intentionally not implemented until its SQL and fencing
semantics are specified. Starting this module cannot execute user actions.
"""


def main() -> int:
    raise RuntimeError("Worker queue adapter is not implemented yet")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
