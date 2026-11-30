"""Canonical role names. Display labels may contain spaces; actor IDs do not."""
from typing import Literal, get_args

TaskRole = Literal['ProjectManager', 'ProductManager', 'TechnicalManager', 'Worker', 'Operator']
TASK_ROLES = get_args(TaskRole)
ROLES = ('Wingman', *TASK_ROLES, 'Lead')
