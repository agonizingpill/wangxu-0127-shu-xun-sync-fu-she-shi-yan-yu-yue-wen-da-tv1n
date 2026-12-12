# Tests

Run `python3 -m unittest discover -v` from the project directory. The suite opens temporary stores and does not require the deployed API.

Where pytest is already available, `pytest -q` may run the same unittest-compatible suite. Deployment and the standard-library test runner require no package installation. Use `python3 -m app demo` to replay the domain example as a JSON document.

The booking acceptance suite (`tests/test_booking_rules.py`) covers fill-rule ordering, the two-paragraph limit, consult receipt idempotency and chapter lookup, late edition withdrawal isolation, cross-policy/new-proposal behavior, manual-review marking, and the 100-proposal × 8-edition / 100-query 8 ms SLA. The same end-to-end scenario with a JSON report runs via `python3 -m app booking-check` or `python3 scripts/verify_booking.py`.
