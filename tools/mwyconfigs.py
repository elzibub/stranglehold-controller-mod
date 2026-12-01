# Decompile Midway MwyInput control configs (MwyControlConfig objects) back to their
# script form. Each compiled statement keeps its source in mFunctionDefinition.
# usage: mwyconfigs.py <Startup_xxx.xxx> <outdir>
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import load_pkg
from ue3props import export_props

KW = {'MwyInputSignalFunction': 'Signal', 'MwyInputSetSignalFunction': 'SetSignal',
      'MwyInputTriggerFunction': 'Trigger', 'MwyInputAxisFunction': 'Axis',
      'MwyInputMacroFunction': 'Macro', 'MwyInputFloatOptionFunction': 'FloatOption',
      'MwyInputIntOptionFunction': 'IntOption', 'MwyInputButtonGroup': 'ButtonGroup'}


def props(p, i):
    return {pr.key(): pr.value for pr in export_props(p, i)}


def stmt_text(p, i):
    cls = p.clsname(p.exports[i - 1]); pr = props(p, i)
    if cls == 'MwyInputComment':
        return pr.get('mCommentText', '//')
    fd = pr.get('mFunctionDefinition'); sig = pr.get('mSignal', pr.get('ParameterString'))
    if cls == 'MwyInputMacroFunction':
        return f"Macro('{pr.get('mMacroName', sig)}') : {fd}"
    s = f"{KW.get(cls, cls)}('{sig}') : {fd}"
    if 'mCommand' in pr:
        s += f"    /* command: {pr['mCommand']} */"
    return s


def decompile(p, i):
    lines = [f'// ===== {p.fullname(i)} =====']
    for k, v in props(p, i).items():
        if k == 'Includes':
            lines += [f"#include('{p.fullname(r[1])}')" for r in v]
        elif k == 'StatementSet':
            lines += [stmt_text(p, r[1]) for r in v]
        else:
            lines.append(f'// prop {k} = {v!r}')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    p = load_pkg(sys.argv[1]); outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    n = 0
    for i, e in enumerate(p.exports):
        if p.clsname(e) == 'MwyControlConfig':
            open(os.path.join(outdir, p.fullname(i + 1) + '.mwy'), 'w').write(decompile(p, i + 1)); n += 1
    print(n, 'configs written to', outdir)
