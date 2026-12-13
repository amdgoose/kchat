"""Run before shipping behavior changes; each group uses isolated fixtures/processes."""

import subprocess, sys
from pathlib import Path

groups = [
    [
        'test_turn_policy.py',
        'test_account_tools.py',
        'test_personal_tools.py',
        'test_agent_jobs.py',
        'test_sandbox_pdf_exports.py',
        'test_chat_stream.py',
        'test_app.py',
        'test_features.py',
        'test_admin_accounts.py',
        'test_delete.py',
        'test_current_time.py',
        'test_web_sources.py',
    ],
    ['test_documents.py'],
    ['test_image_reference.py', 'test_video_reference.py'],
    ['test_whatsapp_handoff.py'],
    ['test_native_delivery.py', 'test_native_safe_files.py'],
]
for group in groups:
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', *group, '-q', '--tb=short'], cwd=Path(__file__).resolve().parent
    )
    if result.returncode:
        raise SystemExit(result.returncode)
print('KChat behavior checks passed.')
