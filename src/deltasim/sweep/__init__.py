# SPDX-License-Identifier: GPL-2.0-or-later
"""Parameter sweeps: many runs of an experiment, in parallel, resumed after a crash.

A sweep file (configs/sweeps/*.yaml, deltasim.sweep.spec) names an experiment,
its factors and their levels, and the seeds. ``deltasim sweep`` runs every
combination on every seed, several at a time, each run in a folder of its
own (deltasim.sweep.execute); ``deltasim collect`` joins the summaries into
one table (deltasim.sweep.collect). docs/reference/sweeps.md describes the
file, the folders and the table.
"""
