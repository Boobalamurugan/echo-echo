"""Frozen GUI entry point and noninteractive distribution diagnostics."""
import sys

if sys.argv[1:2] == ['--self-test']:
    from voice_assistant.distribution_check import run
    raise SystemExit(run(sys.argv[2:]))
from voice_assistant.main import main
raise SystemExit(main())
