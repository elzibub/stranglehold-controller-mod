# Enable the console (Xbox 360) gamepad control scripts inside the PC Startup_<lang>.xxx
# packages, without changing any object's size.
#
# The PC build still contains Midway's complete console MwyInput configs
# (ControllerConfigs.*) next to the PC ones (PCControllerConfigs.*). Every edit here is
# a same-size, in-place rewrite of an existing value:
#   * include swap   - repoint a redundant entry of a PC config's Includes[] to a console config
#   * statement swap - repoint a StatementSet[] slot (usually a commented-out line) to an
#                      existing compiled console statement object
#   * text-op edits  - set MwyInputTextOp.ControllerId 0 -> -1 (the injector sends gamepad
#                      events as controller -1, like the PC keyboard) and swap equal-length
#                      key strings (PS3-Japan A/B layout -> Xbox layout)
# Only the 128 KiB LZO blocks that contain edits are recompressed.
#
# Config de-duplication rule (UMwyInputHandler, 0x4a31d0): a set loads each config *name*
# once, and a config registers its own name before its includes. So a PC config can never
# include the same-named console config; we use uniquely named donors instead.
#
# usage: patch_startup.py [--check] <Startup_xxx.xxx> [out.xxx]
import sys, os, struct
sys.path.insert(0, os.path.dirname(__file__))
from ue3pkg import Pkg
from ue3props import export_props
import lzochunks


class Sel:
    """Selects a statement inside a config's StatementSet."""
    def __init__(self, signal=None, comment=None, first_comment=False):
        self.signal, self.comment, self.first_comment = signal, comment, first_comment

    def __repr__(self):
        return (f'signal={self.signal!r}' if self.signal else
                f'comment~{self.comment!r}' if self.comment else 'first comment')


# any comment object works as a no-op statement (UMwyInputComment::IsExecutable returns false);
# NormalConfig is not used by the PC build (PCConfig is).
NULL_STMT = ('PCControllerConfigs.NormalConfig', Sel(first_comment=True))

PATCHES = [
    # --- gameplay ---------------------------------------------------------------------
    ('include', 'PCControllerConfigs.PCConfig', 'PCControllerConfigs.CommonActions',
     'ControllerConfigs.XBoxActions',
     'gameplay: base PC config also loads the 360 action set (CommonActions only re-included CommonMacros)'),
    ('stmt', 'PCControllerConfigs.Movement', Sel(comment="Signal('Desire_CameraOrbitX')"),
     ('ControllerConfigs.Movement', Sel(signal='Desire_MoveX')),
     'gameplay: analog left stick strafe (into a commented-out slot)'),
    ('stmt', 'PCControllerConfigs.Movement', Sel(comment="Signal('Desire_CameraOrbitY')"),
     ('ControllerConfigs.Movement', Sel(signal='Desire_MoveY')),
     'gameplay: analog left stick forward/back (into a commented-out slot)'),
    ('stmt', 'ControllerConfigs.XBoxActions', Sel(signal='Desire_CinemaCam'),
     ('ControllerConfigs.UI0Common', Sel(signal='UI_ButtonStart0')),
     'gameplay: Start opens the pause menu (replaces dev-only Z+LB cinema cam)'),
    ('stmt', 'ControllerConfigs.XBoxActions', Sel(signal='Desire_FreeCamSwitchControl'),
     ('ControllerConfigs.UI0Common', Sel(signal='UI_ButtonStart_Released0')),
     'gameplay: Start release (replaces dev-only free-cam switch chord)'),
    ('stmt', 'ControllerConfigs.XBoxActions', Sel(signal='Desire_FreeCam'),
     NULL_STMT,
     'gameplay: disable dev free-camera stick-click chord'),
    ('stmt', 'ControllerConfigs.XBoxActions', Sel(signal='Desire_AutomaticInteraction'),
     NULL_STMT,
     'gameplay: keep the PC definition of Desire_AutomaticInteraction (avoid changing KB/M feel)'),
    # --- menus ------------------------------------------------------------------------
    ('include', 'PCControllerConfigs.UI0', 'PCControllerConfigs.CommonMacros',
     'ControllerConfigs.UI0PS3Japan',
     'menus: D-pad/stick navigation + accept/cancel (UI0PS3Japan is uniquely named; includes UI0Common)'),
    ('textop', 'ControllerConfigs.UI0PS3Japan', {'XBoxTypeS_B': 'XBoxTypeS_A', 'XBoxTypeS_A': 'XBoxTypeS_B'}, None,
     'menus: A = accept, B = cancel (undo the Japanese PS3 swap)'),
    ('stmt', 'PCControllerConfigs.UIStartButton0', Sel(first_comment=True),
     ('ControllerConfigs.UIStartButton0', Sel(signal='UI_ButtonStart0')),
     'menus: Start button config'),
    ('stmt', 'PCControllerConfigs.UISelectButton0', Sel(first_comment=True),
     ('ControllerConfigs.UISelectButton0', Sel(signal='UI_ButtonSelect0')),
     'menus: Back/Select button config'),
    ('ctrlid', ['ControllerConfigs.UI0PS3Japan', 'ControllerConfigs.UI0Common',
                'ControllerConfigs.UIStartButton0', 'ControllerConfigs.UISelectButton0'], 0, -1,
     'menus: per-pad key reads (#0) -> injected controller id -1'),
    # --- special sequences ------------------------------------------------------------
    ('include', 'PCControllerConfigs.CinemaCameraConfig', 'PCControllerConfigs.CommonActions',
     'ControllerConfigs.CinemaCameraConfigPS3Japan',
     'cinematics: A/Start action, sticks drive cinema camera'),
    ('textop', 'ControllerConfigs.CinemaCameraConfigPS3Japan', {'XBoxTypeS_B': 'XBoxTypeS_A'}, None,
     'cinematics: A instead of PS3-Japan circle'),
    ('stmt', 'PCControllerConfigs.MexicanStandoffConfig', Sel(signal='Desire_FreeCam'),
     ('ControllerConfigs.MexicanStandoffConfig', Sel(signal='Desire_Shoot')),
     'standoff: RT shoots (replaces dev free-cam chord)'),
    ('stmt', 'PCControllerConfigs.HelicopterTurretConfig', Sel(comment="Signal('Desire_FreeCam')"),
     ('ControllerConfigs.HelicopterTurretConfig', Sel(signal='Desire_Shoot')),
     'turret: RT shoots (into a commented-out slot)'),
    ('stmt', 'PCControllerConfigs.HelicopterTurretConfig', Sel(comment="Signal('Desire_FreeCamSwitchControl')"),
     ('ControllerConfigs.HelicopterTurretConfig', Sel(signal='Tequila_Time')),
     'turret: RB Tequila Time (into a commented-out slot)'),
    ('include', 'PCControllerConfigs.GuitarCaseConfig', 'PCControllerConfigs.CommonActions',
     'ControllerConfigs.Targeting',
     'guitar case: right-stick camera'),
    ('stmt', 'PCControllerConfigs.GuitarCaseConfig', Sel(first_comment=True),
     ('ControllerConfigs.GuitarCaseConfig', Sel(signal='Desire_GuitarCaseDrop')),
     'guitar case: A drops the case (into a commented-out slot)'),
]


class Patcher:
    def __init__(self, plain):
        self.buf = bytearray(plain)
        self.p = Pkg('mem', bytes(plain))
        self.byname = {self.p.fullname(i + 1): i + 1 for i in range(len(self.p.exports))}
        self.log = []

    def idx(self, name):
        if name not in self.byname:
            raise KeyError(f'object not found: {name}')
        return self.byname[name]

    def prop(self, idx, pname):
        for pr in export_props(self.p, idx):
            if pr.name == pname:
                return pr
        raise KeyError(f'{self.p.fullname(idx)} has no {pname}')

    def put_i32(self, off, value, expect):
        cur, = struct.unpack_from('<i', self.buf, off)
        if cur == value:
            return False                      # already applied
        if cur != expect:
            raise ValueError(f'unexpected value {cur} at {off:#x} (wanted {expect})')
        struct.pack_into('<i', self.buf, off, value)
        return True

    def find_stmt(self, cfg, sel):
        pr = self.prop(self.idx(cfg), 'StatementSet')
        for k, (_, ref) in enumerate(pr.value):
            if ref <= 0:
                continue
            cls = self.p.clsname(self.p.exports[ref - 1])
            vals = {q.name: q.value for q in export_props(self.p, ref)}
            if sel.signal and cls != 'MwyInputComment' and vals.get('mSignal') == sel.signal:
                return pr, k, ref
            if cls == 'MwyInputComment' and (sel.first_comment or
                                             (sel.comment and sel.comment in vals.get('mCommentText', ''))):
                return pr, k, ref
        return None

    def apply(self, patch):
        kind, desc = patch[0], patch[-1]
        changed = 0
        if kind == 'include':
            _, cfg, old, new, _ = patch
            pr = self.prop(self.idx(cfg), 'Includes')
            refs = [r for _, r in pr.value]
            oi, ni = self.idx(old), self.idx(new)
            if ni in refs:
                k = refs.index(ni); changed = 0
            elif oi in refs:
                k = refs.index(oi)
                changed = self.put_i32(pr.value_off + 4 + 4 * k, ni, oi)
            else:
                raise ValueError(f'{cfg}: neither {old} nor {new} in Includes')
        elif kind == 'stmt':
            _, cfg, sel, (dcfg, dsel), _ = patch
            donor = self.find_stmt(dcfg, dsel)
            if not donor:
                raise ValueError(f'donor not found: {dcfg} {dsel}')
            pr = self.prop(self.idx(cfg), 'StatementSet')
            refs = [r for _, r in pr.value]
            slot = self.find_stmt(cfg, sel)
            if slot:
                _, k, old = slot
                changed = self.put_i32(pr.value_off + 4 + 4 * k, donor[2], old)
            elif donor[2] in refs:
                changed = 0                                     # already applied
            else:
                raise ValueError(f'slot not found: {cfg} {sel}')
        elif kind == 'ctrlid':
            _, cfgs, old, new, _ = patch
            for cfg in cfgs:
                for name, i in self.byname.items():
                    if name.startswith(cfg + '.') and self.p.clsname(self.p.exports[i - 1]) == 'MwyInputTextOp':
                        for pr in export_props(self.p, i):
                            if pr.name == 'ControllerId' and pr.value in (old, new):
                                changed += self.put_i32(pr.value_off, new, old)
        elif kind == 'textop':
            _, cfg, mapping, _, _ = patch
            # each op is rewritten at most once per run (checked against the buffer), so a swap such
            # as A<->B is not undone by the reverse mapping. A swap is NOT idempotent across runs:
            # patch_file() relies on _already() to never re-apply to a patched package.
            for name, i in self.byname.items():
                if not (name.startswith(cfg + '.') and self.p.clsname(self.p.exports[i - 1]) == 'MwyInputTextOp'):
                    continue
                for pr in export_props(self.p, i):
                    if pr.name != 'InputSignal' or pr.value not in mapping:
                        continue
                    n, = struct.unpack_from('<i', self.buf, pr.value_off)
                    cur = bytes(self.buf[pr.value_off + 4: pr.value_off + 4 + n - 1]).decode('latin-1')
                    if cur != pr.value:
                        continue                                # already rewritten in this run
                    new = mapping[pr.value].encode('latin-1')
                    if len(new) != n - 1:
                        raise ValueError('text op swap must keep the string length')
                    self.buf[pr.value_off + 4: pr.value_off + 4 + n - 1] = new
                    changed += 1
        self.log.append((desc, changed))
        return changed


def _load(orig):
    if b'\x00\x00\x02\x00' != orig[4:8]:
        raise SystemExit('not a fully-compressed package')
    plain = lzochunks.decompress(orig)
    return plain, Patcher(plain)


def _already(pt):
    # an already-patched file has PCConfig including XBoxActions
    pc = pt.prop(pt.idx('PCControllerConfigs.PCConfig'), 'Includes')
    return pt.idx('ControllerConfigs.XBoxActions') in [r for _, r in pc.value]


def is_patched(path):
    """True if this Startup_<lang>.xxx already has the gamepad configs enabled."""
    return _already(_load(open(path, 'rb').read())[1])


def patch_file(src, dst=None, check=False, verbose=False):
    """Patch src into dst (an already-patched src is copied unchanged). Returns a summary line."""
    orig = open(src, 'rb').read()
    plain, pt = _load(orig)
    if _already(pt):
        if dst and not check:
            open(dst, 'wb').write(orig)
        return f'{os.path.basename(src)}: already patched' + (' (check only)' if check else '')
    total = 0
    for patch in PATCHES:
        total += pt.apply(patch)
    if verbose:
        for desc, n in pt.log:
            print(f'  [{n:3d}] {desc}')
    if len(pt.buf) != len(plain):
        raise SystemExit('BUG: size changed')
    # re-parse to make sure the package is still structurally sound
    Pkg('verify', bytes(pt.buf))
    if check:
        return f'{os.path.basename(src)}: {total} edits would be applied (check only)'
    out, nblocks = lzochunks.rebuild(orig, bytes(pt.buf))
    if lzochunks.decompress(out) != bytes(pt.buf):
        raise SystemExit('BUG: rebuilt container does not round-trip')
    if dst:
        open(dst, 'wb').write(out)
    return (f'{os.path.basename(src)}: {total} edits, {nblocks} LZO blocks recompressed, '
            f'{len(orig)} -> {len(out)} bytes')


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    print(patch_file(args[0], args[1] if len(args) > 1 else None,
                     check='--check' in sys.argv, verbose=True))


if __name__ == '__main__':
    main()
