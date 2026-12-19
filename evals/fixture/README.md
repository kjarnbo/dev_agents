# Webhook delivery example

This repo provides small helpers for a webhook sender. No service is needed to run tests.

Run: `python -B -m unittest discover -s tests`.

The configured delivery timeout is in seconds; an explicit per-call override takes precedence.
The retry policy is currently used for webhook responses. Whether a future retry should
cover network exceptions, and the maximum number of attempts, have not been decided.
