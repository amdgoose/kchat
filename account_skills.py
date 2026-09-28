"""Read-only public Hermes guides. No private profile skills or credential capture."""
from pathlib import Path
import account_tools as account

ROOT=Path('/home/arnaud/.hermes/hermes-agent/skills')
GUIDES={
    'docx':'productivity/docx','pdf':'productivity/pdf','xlsx':'productivity/xlsx','powerpoint':'productivity/powerpoint',
    'action-items':'productivity/document-to-action-items','meeting-notes':'productivity/meeting-action-items',
    'weekly-planning':'productivity/weekly-review-planning','citations':'research/grounded-citations',
    'research':'research/arxiv','web-design':'creative/popular-web-designs','p5js':'creative/p5js',
    'architecture-diagram':'creative/architecture-diagram','writing':'creative/humanizer',
    'debugging':'software-development/systematic-debugging','code-review':'software-development/requesting-code-review',
    'simplify-code':'software-development/simplify-code','test-driven-development':'software-development/test-driven-development'}


def read(args,native):
    account.identity(native);name=args.get('name')
    if not name:return {'guides':list(GUIDES)}
    if name not in GUIDES:raise ValueError('Guide inconnu.')
    root=(ROOT/GUIDES[name]).resolve();relative=str(args.get('file','SKILL.md'));p=(root/relative).resolve()
    if not p.is_relative_to(root) or not root.is_relative_to(ROOT.resolve()) or p.suffix.lower() not in ('.md','.txt') or not p.is_file():raise ValueError('Document du guide introuvable.')
    if p.stat().st_size>100000:raise ValueError('Guide trop long.')
    return {'guide':name,'text':p.read_text()[:35000],
        'environment':'Guide général public. Adapter les chemins à /workspace et utiliser kchat_execute, kchat_workspace, kchat_browser. Les outils administratifs, installations système et identifiants cités dans le guide ne sont pas disponibles. Ne pas demander les secrets d’un autre compte.'}
