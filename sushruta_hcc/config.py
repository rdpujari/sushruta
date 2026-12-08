# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuration loading.

config/assumptions.yaml (shipped) holds geometry, poses and PUBLIC PLACEHOLDER
scenario data. A team's private overlay, kept outside the package, can replace
any `section.key` (e.g. the competition scenario data, scoring weights and
interface limits):

    $SUSHRUTA_PRIVATE  or  ~/.config/sushruta_hcc/scenario_private.yaml

Merge rule: top-level sections merge key by key; each key's value is replaced
as a whole (so an overlay inventory replaces the placeholder inventory).
"""
import os

import yaml

PRIVATE_DEFAULT = '~/.config/sushruta_hcc/scenario_private.yaml'


def private_path():
    return os.path.expanduser(os.environ.get('SUSHRUTA_PRIVATE', PRIVATE_DEFAULT))


def load_assumptions(path):
    with open(path, encoding='utf-8') as fh:
        A = yaml.safe_load(fh)
    priv = private_path()
    A['_private_overlay'] = None
    if os.path.isfile(priv):
        with open(priv, encoding='utf-8') as fh:
            over = yaml.safe_load(fh) or {}
        for section, val in over.items():
            if isinstance(val, dict) and isinstance(A.get(section), dict):
                A[section].update(val)
            else:
                A[section] = val
        A['_private_overlay'] = priv
    return A
