"""Prepara os recursos estáticos para a CDN da Vercel, sem incluir uploads."""
from pathlib import Path
import shutil

root = Path(__file__).resolve().parent
for name in ('css', 'img', 'js'):
    shutil.copytree(root / 'static' / name, root / 'public' / 'static' / name, dirs_exist_ok=True)
