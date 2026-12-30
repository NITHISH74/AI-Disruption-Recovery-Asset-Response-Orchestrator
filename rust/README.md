# Native seat allocation

The optional extension implements the priority-ordered seat allocation loop. Python builds eligible routes, orders bookings, calculates costs and explanations, and checks approval rules. The extension returns booking-to-service assignments. The existing Python allocator is the default and is used if the extension cannot be imported.

Build from the repository root with a Rust toolchain and the application's Python interpreter.

```sh
python -m pip install ./rust
```

Enable individual kernels with `SYNCRIA_NATIVE_IMPACT=1` for the booking and connection scan, `SYNCRIA_NATIVE_ROUTES=1` for eligible route grouping and sorting, and `SYNCRIA_NATIVE_SEATS=1` for seat assignment. Set `SYNCRIA_NATIVE_OPTIONS=1` for cancellation candidate enumeration and per-option passenger metrics, and `SYNCRIA_NATIVE_PRIORITY=1` for passenger scoring and ordering. Python resolves timestamp and support flags for priority, validates operational rules, chooses the winning candidate, and assembles prices, plans and explanations. The route index supports the existing direct services and onward connection checks. Compare both backends using `python -m scripts.bench_planner --scale 100 --repeats 9 --process-memory`. The output hash covers the complete impact and plans. `python -m pytest tests/test_recovery.py` compares both backends across the four supported incident types. The parity test skips when the extension is absent.

The extension releases the Python GIL during route indexing and allocation. The cascade scan reads the original Python booking dictionaries and releases no booking data into a separate copy. Its Python inputs still need to be converted to Rust values. Run each configuration in a fresh process for comparable peak resident memory including Python, Rust and the fixture. Python's tracemalloc measures the Python side only.
