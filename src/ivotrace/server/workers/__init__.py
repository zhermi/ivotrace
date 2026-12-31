"""Scan jobs (ADR 0009): each scan runs in a new process, watched by the server.

``job`` describes a scan and its outcome, ``child`` is what runs in the scan
process, and ``process`` starts that process and enforces the time limit,
the memory limit and cancellation.
"""
