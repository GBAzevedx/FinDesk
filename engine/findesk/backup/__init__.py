"""Central de backups do FinDesk (backup manual/automático, verificação, retenção e restauração).

Este ``__init__`` não importa nada de propósito: ``services/workspace.py`` importa
``findesk.backup.journal`` (recuperação de restauração interrompida) e um import aqui
criaria um ciclo. Ver docs/BACKUP_RECOVERY.md.
"""
