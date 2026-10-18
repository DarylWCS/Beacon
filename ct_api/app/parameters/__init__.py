"""Operating parameters: shift times, tolerances, cut-offs and the amber / red levels the
status views judge by. Keyed in ct-config (Parameters), stored in ct_config.parameters
(the master copy), pushed to ClickHouse ct_plan.parameter_values like budgets, and read
through ct_reporting.dv_parameter.

Design: docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md, "Objects
to build" 1; plan docs/superpowers/plans/2026-10-17-beacon-ai-question-card.md 2.1.
"""
